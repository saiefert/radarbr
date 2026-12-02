#!/usr/bin/env python3
"""
RadarBR — Coletor de Empregos do Maringa.Com (https://empregos.maringa.com).

Fonte local de Maringá/PR (~1.100 vagas ativas), muito mais ampla que a API nacional para a cidade.
Sem chave e sem LLM: a listagem é HTML paginado e cada vaga traz JSON-LD `JobPosting` + campos rotulados
(`<b>Bairro</b>: Zona 04`, Área, Escolaridade, Faixa Salarial, Publicado/Republicado em).

Fluxo (incremental, gentil com o site: 1 requisição a cada 1,5 s; o site anuncia limite de 50/min):
  1. Percorre a listagem filtrada pela cidade (`cidade=Maringá&ordem=publicacao`).
  2. Vaga ainda listada e já gravada: só renova `data_fim_local` (hoje + 3 dias), sem baixar a página.
     Vaga que some da listagem expira sozinha em até 3 dias.
  3. Vaga nova: baixa a página, extrai os campos e grava pelo mesmo `build_job_occurrence` do
     `ingest_jobs.py` (mesmas regras de consultoria, rede multi-loja, cache -> OSM -> Google).
     O campo Bairro vem do cadastro do recrutador: só vale para empresa local que contrata.
  4. Duplicata de outra fonte (mesmo `dedup_fingerprint`, ex.: a mesma vaga no LinkedIn) é pulada.

Uso:
  python scripts/ingest_maringacom_jobs.py --dry-run --max-details 30
  python scripts/ingest_maringacom_jobs.py --max-details 600 --max-google-calls 20
"""

from __future__ import annotations

import argparse
import html as html_lib
import json
import re
import ssl
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from typing import Any

from ingest_jobs import _build_ssl_context, build_job_occurrence, classify_job_area, clean_company_display
from radarbr_lib import (
    DEFAULT_USER_AGENT,
    LayeredGeocoder,
    SupabaseClient,
    get_env,
    load_local_dev_vars,
    normalize_text,
)

BASE_URL = "https://empregos.maringa.com"
SOURCE_DOMAIN = "empregos.maringa.com"
ID_PREFIX = "mc"  # occurrences.id = job-<cidade>-mc<id do anúncio>: não colide com os ids da API nacional
REQUEST_INTERVAL_SEC = 1.5
LISTED_TTL_DAYS = 3  # renovado a cada coleta (2x/dia); vaga fora da listagem some em até 3 dias
DEFAULT_MAX_PAGES = 40
DEFAULT_MAX_DETAILS = 600
DEFAULT_MAX_GEO = 40
FINGERPRINT_LOOKBACK_DAYS = 60
CHALLENGE_BACKOFF_SEC = 45.0
MAX_CONSECUTIVE_CHALLENGES = 3

# Cidades que o site filtra -> (nome exato do filtro `cidade=`, UF, trecho da URL da vaga)
SITE_CITIES: dict[str, tuple[str, str, str]] = {
    "maringa-pr": ("Maringá", "PR", "maringa"),
}

# 34 áreas do site (rótulos exatos do filtro) -> 8 áreas da camada Empregos. `None` = ambígua: decide pelo título.
_SITE_AREAS: dict[str, str | None] = {
    "Administrativo/Escritório": "adm_financas",
    "Agricultura, Pecuária e Pesca": "operacoes_logistica",
    "Arquitetura, Decoração e Urbanismo": None,
    "Artes, Lazer, Literatura e Entretenimento": "educacao_midia",
    "Auditoria e Controladoria": "adm_financas",
    "Ciências, Pesquisa e Desenvolvimento": "tecnologia_dados",
    "Comércio Exterior": "adm_financas",
    "Comércio Varejista, Atacadista e Distribuição": "comercio_vendas",
    "Construção Civil e Imobiliário": "operacoes_logistica",
    "Consultoria e Auditoria": "adm_financas",
    "Educação, Treinamento e Idiomas": "educacao_midia",
    "Engenharia": "tecnologia_dados",
    "Esportes e Atividades Físicas": None,
    "Estética, Moda e Beleza": "atendimento_servicos",
    "Financeiro, Contabilidade e Economia": "adm_financas",
    "Indústria, Manufatura e Produção": "operacoes_logistica",
    "Informática, TI, Internet e Telecomunicação": "tecnologia_dados",
    "Jurídico / Advocacia": "adm_financas",
    "Marketing": "educacao_midia",
    "Meio Ambiente": None,
    "Mídia (Veic. Comunic.) e Jornalismo": "educacao_midia",
    "Publicidade, Propaganda e RP": "educacao_midia",
    "Restaurantes e Bares": "atendimento_servicos",
    "Recursos Humanos": "adm_financas",
    "Saúde, Trat.Terapêuticos e Hospitalar": "saude",
    "Seguro e Previdência Privada": "adm_financas",
    "Serviços": None,
    "Setor Público e ONG´s": None,
    "Técnicos: Manutenção, Instalação e Reparos": "operacoes_logistica",
    "Telemarketing e Atend. ao Cliente": "atendimento_servicos",
    "Transporte: Terrestre, Marítimo e Aéreo": "operacoes_logistica",
    "Turismo e Hotelaria": "atendimento_servicos",
    "Vendas": "comercio_vendas",
    "Veterinária e Zoologia": "saude",
}
SITE_AREA_TO_JOB_TIPO: dict[str, str | None] = {normalize_text(k): v for k, v in _SITE_AREAS.items()}

# Agências locais que o nome não denuncia como consultoria (o bairro do anúncio é o escritório delas)
_LOCAL_AGENCY_RE = re.compile(r"\b(proe|job solucoes|agencia de estagio|integrador de estagio)\b")

_JOB_LINK_RE = re.compile(r'href="(?:https://empregos\.maringa\.com)?/vaga-emprego/(\d+)/([^/"]+)/([^/"]+)/([a-z]{2})"')
_FIELD_RE = re.compile(r'<div class="col-12[^"]*">\s*<b>\s*([^<]+?)\s*</b>(.*?)</div>', re.S)


class CloudflareChallenge(RuntimeError):
    """O Cloudflare do site pediu verificação de navegador (comum em IPs de datacenter)."""


def _clean(fragment: str) -> str:
    text = re.sub(r"<br\s*/?>", " ", fragment)
    text = re.sub(r"<[^>]+>", " ", text)
    return re.sub(r"\s+", " ", html_lib.unescape(text)).strip()


def parse_listing(page_html: str) -> tuple[list[dict[str, str]], int]:
    """Retorna (vagas na ordem da página, sem repetição; número da última página, 0 se não houver paginação)."""
    jobs: list[dict[str, str]] = []
    seen: set[str] = set()
    for m in _JOB_LINK_RE.finditer(page_html):
        job_id, slug, city_seg, uf = m.groups()
        if job_id in seen:
            continue
        seen.add(job_id)
        jobs.append(
            {
                "id": job_id,
                "url": f"{BASE_URL}/vaga-emprego/{job_id}/{slug}/{city_seg}/{uf}",
                "city_seg": city_seg,
                "uf": uf.upper(),
            }
        )
    last_page = 0
    for href, label in re.findall(r'<a class="page-link[^"]*"[^>]*href="([^"]*)"[^>]*aria-label="([^"]*)"', page_html):
        m = re.search(r"vagas-de-emprego=(\d+)", html_lib.unescape(href))
        if m and normalize_text(label).startswith("ultima"):
            last_page = int(m.group(1))
    return jobs, last_page


def _parse_json_ld(page_html: str) -> dict[str, Any]:
    for raw in re.findall(r'<script type="application/ld\+json">(.*?)</script>', page_html, re.S):
        if "JobPosting" not in raw:
            continue
        try:
            data = json.loads(raw, strict=False)
            if isinstance(data, dict):
                return data
        except json.JSONDecodeError:
            pass
        # JSON-LD montado à mão pelo site pode vir inválido: recupera os campos essenciais por regex
        out: dict[str, Any] = {}
        for key in ("title", "datePosted", "validThrough", "employmentType"):
            m = re.search(rf'"{key}"\s*:\s*"([^"]*)"', raw)
            if m:
                out[key] = m.group(1)
        m = re.search(r'"hiringOrganization"\s*:\s*\{[^}]*?"name"\s*:\s*"([^"]*)"', raw, re.S)
        if m:
            out["hiringOrganization"] = {"name": m.group(1)}
        return out
    return {}


def _parse_br_datetime(text: str) -> str:
    """'02/12/2026 12:31' -> '2026-12-02T12:31:00-03:00' (Maringá não tem horário de verão)."""
    m = re.search(r"(\d{2})/(\d{2})/(\d{4})(?:\s+(\d{2}):(\d{2}))?", text or "")
    if not m:
        return ""
    d, mo, y, hh, mm = m.groups()
    if hh is None:
        return f"{y}-{mo}-{d}"
    return f"{y}-{mo}-{d}T{hh}:{mm}:00-03:00"


def parse_job_page(page_html: str, url: str) -> dict[str, Any] | None:
    """Extrai os dados de uma página de vaga. Retorna None se não for uma vaga válida."""
    ld = _parse_json_ld(page_html)
    fields: dict[str, str] = {}
    for label, value in _FIELD_RE.findall(page_html):
        key = normalize_text(_clean(label)).rstrip(":").strip()
        if key and key not in fields:
            fields[key] = _clean(value).lstrip(":").strip()

    title = _clean(str(ld.get("title") or ""))
    if not title:
        m = re.search(r"<title>(.*?)\s+em\s+[^|<]*\|", page_html, re.S)
        title = _clean(m.group(1)) if m else ""
    m_id = re.search(r"/vaga-emprego/(\d+)/", url)
    if not title or not m_id:
        return None

    org = ld.get("hiringOrganization")
    company = _clean(str(org.get("name") or "")) if isinstance(org, dict) else ""

    if "desejo candidato sem experiencia" in fields:
        experiencia = "sem"
    elif "desejo candidato com experiencia" in fields:
        experiencia = "com"
    else:
        experiencia = normalize_text(fields.get("experiencia", ""))

    published = _parse_br_datetime(fields.get("republicado em") or fields.get("publicado em") or "")
    if not published:
        published = str(ld.get("datePosted") or "")[:10]

    valid_through = ""
    m_vt = re.match(r"(\d{4}-\d{2}-\d{2})", str(ld.get("validThrough") or ""))
    if m_vt:
        valid_through = m_vt.group(1)

    salary = fields.get("faixa salarial", "")
    if normalize_text(salary) in ("a combinar", ""):
        salary = ""

    return {
        "id": m_id.group(1),
        "url": url,
        "title": title,
        "company": company,
        "published_at": published,
        "valid_through": valid_through,
        "employment_type": str(ld.get("employmentType") or ""),
        "area_site": fields.get("area", ""),
        "escolaridade": fields.get("escolaridade", ""),
        "salario": salary,
        "experiencia": experiencia,
        "bairro": fields.get("bairro", ""),
        "cidade_uf": fields.get("cidade - uf", ""),
    }


def map_site_area(area_site: str, title: str) -> str:
    """Área do site -> área da camada. Ambígua ou desconhecida: título; sem pista, 'Serviços' vira atendimento."""
    key = normalize_text(area_site)
    mapped = SITE_AREA_TO_JOB_TIPO.get(key)
    if mapped:
        return mapped
    by_title = classify_job_area(None, title)
    if by_title != "outro_emprego":
        return by_title
    if key == normalize_text("Serviços"):
        return "atendimento_servicos"
    return "outro_emprego"


def to_portal_job(parsed: dict[str, Any], today_date: date) -> dict[str, Any]:
    """Converte a vaga do site no formato que `build_job_occurrence` consome."""
    title = parsed["title"]
    exp = parsed.get("experiencia") or ""
    seniority = "entry level" if exp == "sem" else ""
    employment = normalize_text(parsed.get("employment_type") or "")
    job_type = "estagio" if employment == "intern" else ""

    valid_until = today_date + timedelta(days=LISTED_TTL_DAYS)
    if parsed.get("valid_through"):
        try:
            valid_until = min(valid_until, date.fromisoformat(parsed["valid_through"]))
        except ValueError:
            pass

    company_norm = normalize_text(clean_company_display(parsed.get("company") or ""))
    extra = {
        "area_fonte": parsed.get("area_site") or "",
        "escolaridade": parsed.get("escolaridade") or "",
        "experiencia_fonte": {"sem": "Sem experiência", "com": "Com experiência"}.get(exp, ""),
        "bairro_fonte": parsed.get("bairro") or "",
    }
    return {
        "id": f"{ID_PREFIX}{parsed['id']}",
        "title": title,
        "company": parsed.get("company") or "",
        "url": parsed["url"],
        "area_tipo": map_site_area(parsed.get("area_site") or "", title),
        "seniority": seniority,
        "job_type": job_type,
        "work_model": "",
        "remote": False,
        "salary_label": parsed.get("salario") or "",
        "origin_domain": SOURCE_DOMAIN,
        "published_at": parsed.get("published_at") or "",
        "published_at_precision": "" if "T" in (parsed.get("published_at") or "") else "day",
        "bairro": parsed.get("bairro") or "",
        "via_consultoria": bool(company_norm and _LOCAL_AGENCY_RE.search(company_norm)),
        "valid_until": valid_until.isoformat(),
        "extra": extra,
    }


class MaringaComClient:
    """HTTP gentil: 1 requisição a cada 1,5 s, User-Agent honesto, retry em 429/5xx."""

    def __init__(self, min_interval: float = REQUEST_INTERVAL_SEC) -> None:
        self.min_interval = min_interval
        self._last_req = 0.0
        # Contexto TLS padrão do urllib: o do certifi muda a impressão digital TLS e o Cloudflare do site
        # passa a desafiar toda requisição. Certifi só entra se a verificação de certificado falhar.
        self._ssl_ctx: ssl.SSLContext | None = None
        self.requests = 0

    def get(self, url: str) -> str:
        for attempt in range(3):
            wait = self.min_interval - (time.time() - self._last_req)
            if wait > 0:
                time.sleep(wait)
            self._last_req = time.time()
            self.requests += 1
            req = urllib.request.Request(
                url,
                headers={
                    "User-Agent": DEFAULT_USER_AGENT,
                    "Accept": "text/html,application/xhtml+xml",
                    "Accept-Language": "pt-BR,pt;q=0.9",
                },
            )
            try:
                with urllib.request.urlopen(req, timeout=30, context=self._ssl_ctx) as resp:
                    return resp.read().decode("utf-8", errors="replace")
            except urllib.error.HTTPError as exc:
                body = exc.read().decode("utf-8", errors="replace")
                if exc.code in (403, 503) and ("_cf_chl_opt" in body or "Just a moment" in body):
                    # O desafio é intermitente (pontuação do Cloudflare): esperar costuma bastar
                    if attempt < 2:
                        time.sleep(CHALLENGE_BACKOFF_SEC * (attempt + 1))
                        continue
                    raise CloudflareChallenge(f"Cloudflare pediu verificação em {url}") from exc
                if exc.code == 404:
                    return ""
                if exc.code in (429, 500, 502, 503, 504) and attempt < 2:
                    time.sleep(10.0 * (attempt + 1))
                    continue
                raise
            except urllib.error.URLError as exc:
                if isinstance(exc.reason, ssl.SSLCertVerificationError) and self._ssl_ctx is None:
                    self._ssl_ctx = _build_ssl_context()
                    continue
                if attempt < 2:
                    time.sleep(3.0 * (attempt + 1))
                    continue
                raise
            except (ConnectionError, TimeoutError):
                if attempt < 2:
                    time.sleep(3.0 * (attempt + 1))
                    continue
                raise
        return ""

    def listing_url(self, city_filter: str, uf: str, page: int) -> str:
        params = {"estado": uf, "cidade": city_filter, "ordem": "publicacao"}
        if page > 1:  # página 1 com o parâmetro responde 301 para a URL sem ele
            params["vagas-de-emprego"] = str(page)
        return f"{BASE_URL}/?{urllib.parse.urlencode(params)}"


def collect_listing(
    client: MaringaComClient, city_filter: str, uf: str, city_seg: str, max_pages: int
) -> list[dict[str, str]]:
    """Todas as vagas listadas da cidade, mais recentes primeiro (cards de destaque repetidos entram 1 vez)."""
    collected: list[dict[str, str]] = []
    seen: set[str] = set()
    last_page = max_pages
    page = 1
    while page <= min(last_page, max_pages):
        jobs, reported_last = parse_listing(client.get(client.listing_url(city_filter, uf, page)))
        if page == 1 and reported_last:
            last_page = reported_last
        new = [j for j in jobs if j["id"] not in seen]
        if not new:
            break
        for j in new:
            seen.add(j["id"])
            if j["city_seg"] == city_seg and j["uf"] == uf:
                collected.append(j)
        page += 1
    return collected


def upsert_rows(sb: SupabaseClient, rows: list[dict[str, Any]], errors: list[str]) -> int:
    """Upsert em lotes; se um lote falhar (ex.: fingerprint já usado por outra linha), tenta 1 a 1."""
    done = 0
    for i in range(0, len(rows), 100):
        batch = rows[i : i + 100]
        try:
            sb.upsert("occurrences", "id", batch)
            done += len(batch)
            continue
        except RuntimeError as exc:
            print(f"[aviso] lote falhou, gravando 1 a 1: {str(exc)[:160]}", file=sys.stderr)
        for row in batch:
            try:
                sb.upsert("occurrences", "id", [row])
                done += 1
            except RuntimeError as exc:
                errors.append(f"{row['id']}: {str(exc)[:200]}")
    return done


def main() -> int:
    parser = argparse.ArgumentParser(description="Coleta vagas do empregos.maringa.com para o RadarBR")
    parser.add_argument("--cidade", default="maringa-pr", choices=sorted(SITE_CITIES), help="Cidade do site")
    parser.add_argument("--max-pages", type=int, default=DEFAULT_MAX_PAGES, help="Páginas da listagem (trava)")
    parser.add_argument(
        "--max-details",
        type=int,
        default=DEFAULT_MAX_DETAILS,
        help=f"Máximo de páginas de vaga baixadas por execução (padrão: {DEFAULT_MAX_DETAILS}, ~1,5 s cada)",
    )
    parser.add_argument("--refetch", action="store_true", help="Baixa de novo vagas já gravadas (reprocessa tudo)")
    parser.add_argument("--max-geo", type=int, default=DEFAULT_MAX_GEO, help="Geocodificações externas por execução")
    parser.add_argument("--max-google-calls", type=int, default=20, help="Trava de chamadas Google Places")
    parser.add_argument("--max-osm-calls", type=int, default=120, help="Trava de chamadas OSM/Nominatim")
    parser.add_argument("--no-google", action="store_true", help="Desliga Google Places")
    parser.add_argument("--no-osm", action="store_true", help="Desliga OSM/Nominatim")
    parser.add_argument("--dry-run", action="store_true", help="Não grava no Supabase nem gasta Google")
    parser.add_argument("--worker-name", default="ingest-maringacom-jobs", help="Nome do worker para telemetria")
    args = parser.parse_args()

    dev_vars = load_local_dev_vars()
    sb_url = get_env("SUPABASE_URL", dev_vars)
    sb_key = get_env("SUPABASE_SERVICE_ROLE_KEY", dev_vars)
    if not (sb_url and sb_key):
        print("ERRO: SUPABASE_URL e SUPABASE_SERVICE_ROLE_KEY são obrigatórios (metadados da cidade).", file=sys.stderr)
        return 1
    sb = SupabaseClient(sb_url, sb_key)
    google_key = "" if args.no_google else get_env("GOOGLE_MAPS_API_KEY", dev_vars)
    google_monthly_cap = int(get_env("GOOGLE_GEO_MONTHLY_LIMIT", dev_vars, "3500"))

    city_slug = args.cidade
    city_filter, uf, city_seg = SITE_CITIES[city_slug]
    rows = sb.get("/rest/v1/cities?select=slug,nome,uf,lat,lng,timezone&slug=eq." + urllib.parse.quote(city_slug))
    if not rows:
        print(f"ERRO: cidade {city_slug} não encontrada em public.cities.", file=sys.stderr)
        return 1
    city = rows[0]

    run_id = None
    if not args.dry_run:
        try:
            inserted = sb.post(
                "/rest/v1/ingestion_runs",
                {"worker_name": args.worker_name, "regiao": "cidade", "escopo": "emprego", "status": "running"},
            )
            if isinstance(inserted, list) and inserted:
                run_id = inserted[0].get("run_id")
        except Exception as exc:
            print(f"[aviso] Falha ao registrar início em ingestion_runs: {exc}", file=sys.stderr)

    geocoder = LayeredGeocoder(
        sb=sb,
        google_api_key=google_key,
        google_monthly_cap=google_monthly_cap,
        max_google_calls_per_run=max(0, args.max_google_calls),
        max_osm_calls_per_run=max(0, args.max_osm_calls),
        enable_osm=not args.no_osm,
        dry_run=args.dry_run,
    )
    errors: list[str] = []
    client = MaringaComClient()
    today_date = datetime.now(timezone.utc).date()
    listed: list[dict[str, str]] = []
    upserted = renewed = skipped_dup = 0
    new_rows: list[dict[str, Any]] = []

    try:
        listed = collect_listing(client, city_filter, uf, city_seg, args.max_pages)
        print(f"[listagem] {city['nome']}/{uf}: {len(listed)} vagas listadas ({client.requests} páginas)", flush=True)

        prefix = f"job-{city_slug}-{ID_PREFIX}"
        existing_ids = {
            r["id"]
            for r in sb.get_all(f"/rest/v1/occurrences?select=id&id=like.{urllib.parse.quote(prefix)}*", order="id")
        }
        listed_occ_ids = [f"{prefix}{j['id']}" for j in listed]

        # 1. Vagas ainda listadas e já gravadas: só renova a validade
        to_renew = [oid for oid in listed_occ_ids if oid in existing_ids]
        renew_until = (today_date + timedelta(days=LISTED_TTL_DAYS)).isoformat()
        if not args.dry_run and not args.refetch:
            for i in range(0, len(to_renew), 100):
                chunk = to_renew[i : i + 100]
                sb.patch(f"/rest/v1/occurrences?id=in.({','.join(chunk)})", {"data_fim_local": renew_until})
                renewed += len(chunk)

        # 2. Vagas novas: baixa a página de cada uma
        pending = [j for j, oid in zip(listed, listed_occ_ids, strict=True) if args.refetch or oid not in existing_ids]
        pending = pending[: max(0, args.max_details)]
        parsed_jobs: list[dict[str, Any]] = []
        challenged_in_row = 0
        for idx, j in enumerate(pending, start=1):
            try:
                page_html = client.get(j["url"])
                challenged_in_row = 0
            except CloudflareChallenge as exc:
                challenged_in_row += 1
                if challenged_in_row >= MAX_CONSECUTIVE_CHALLENGES:
                    errors.append(f"{exc} ({MAX_CONSECUTIVE_CHALLENGES}x seguidas; detalhes interrompidos)")
                    print(f"[erro] {errors[-1]}", file=sys.stderr)
                    break
                continue  # fica para a próxima execução
            parsed = parse_job_page(page_html, j["url"])
            if parsed:
                parsed_jobs.append(parsed)
            if idx % 50 == 0:
                print(f"[detalhe] {idx}/{len(pending)}", flush=True)

        # 3. Monta as ocorrências (empresas com mais vagas primeiro: 1 geocodificação ilumina várias)
        comp_freq = Counter(normalize_text(clean_company_display(p["company"])) for p in parsed_jobs)
        parsed_jobs.sort(key=lambda p: -comp_freq[normalize_text(clean_company_display(p["company"]))])

        since = (today_date - timedelta(days=FINGERPRINT_LOOKBACK_DAYS)).isoformat()
        fp_owner = {
            r["dedup_fingerprint"]: r["id"]
            for r in sb.get_all(
                f"/rest/v1/occurrences?select=id,dedup_fingerprint&city_slug=eq.{urllib.parse.quote(city_slug)}"
                f"&escopo=eq.emprego&dedup_fingerprint=not.is.null&data_local=gte.{since}",
                order="id",
            )
        }
        memo: dict[tuple[str, str, str], dict[str, Any] | None] = {}
        for p in parsed_jobs:
            ext_used = geocoder.osm_calls_used + geocoder.google_calls_used
            occ = build_job_occurrence(
                to_portal_job(p, today_date),
                city,
                geocoder,
                memo,
                today_date,
                allow_external_geo=ext_used < max(0, args.max_geo),
            )
            if not occ:
                continue
            owner = fp_owner.get(occ["dedup_fingerprint"])
            if owner and owner != occ["id"]:
                skipped_dup += 1  # mesma vaga já gravada por outra fonte ou anúncio
                continue
            fp_owner[occ["dedup_fingerprint"]] = occ["id"]
            new_rows.append(occ)

        if not args.dry_run:
            upserted = upsert_rows(sb, new_rows, errors)
    except CloudflareChallenge as exc:
        errors.append(str(exc))
        print(f"[erro] {exc}", file=sys.stderr)
    except Exception as exc:  # noqa: BLE001 - registra a falha na telemetria antes de sair
        errors.append(f"{type(exc).__name__}: {exc}")
        print(f"[erro] {type(exc).__name__}: {exc}", file=sys.stderr)

    if args.dry_run:
        print("\n=== Amostra (dry-run) ===")
        for row in new_rows[:20]:
            ex = row.get("extra_json") or {}
            print(
                f"  [{row['precisao']:6s}|{row['geo_fonte']:6s}] {row['tipo']:20s} | "
                f"{ex.get('nivel_label') or '-':13s} | {(ex.get('empresa') or '-')[:26]:26s} | "
                f"{row['titulo'][:44]:44s} | {row['bairro'] or row['endereco'][:35] or 'Card cidade'}"
            )
        prec = Counter(r["precisao"] for r in new_rows)
        print(f"  precisão: {dict(prec)}")

    print(
        f"\nResumo Maringa.Com: listadas={len(listed)} renovadas={renewed} novas={len(new_rows)} "
        f"gravadas={upserted} duplicadas_outra_fonte={skipped_dup} requisicoes={client.requests} "
        f"osm_calls={geocoder.osm_calls_used} google_places_calls={geocoder.google_places_calls_used} "
        f"erros={len(errors)}"
    )

    if run_id and not args.dry_run:
        status = "ok" if not errors else ("partial" if (upserted or renewed) else "error")
        try:
            sb.patch(
                f"/rest/v1/ingestion_runs?run_id=eq.{urllib.parse.quote(str(run_id))}",
                {
                    "status": status,
                    "finished_at": datetime.now(timezone.utc).isoformat(),
                    "itens_lidos": len(listed),
                    "itens_llm": 0,
                    "novos": upserted,
                    "duplicados": skipped_dup,
                    "google_geo_calls": geocoder.google_calls_used,
                    "erros_json": errors[:30],
                },
            )
        except Exception as exc:
            print(f"[aviso] Falha ao fechar ingestion_runs: {exc}", file=sys.stderr)

    return 0 if (not errors or upserted or renewed or args.dry_run) else 1


if __name__ == "__main__":
    raise SystemExit(main())
