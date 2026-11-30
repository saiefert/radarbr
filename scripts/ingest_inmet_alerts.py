#!/usr/bin/env python3
"""
RadarBR — Coletor de Alertas Oficiais do INMET (Clima & Defesa Civil) — Entrega C.

Fonte oficial e estruturada (sem LLM, custo zero de tokens):
  RSS público de avisos meteorológicos do INMET -> https://apiprevmet3.inmet.gov.br/avisos/rss

Cada aviso traz evento (Tempestade, Acumulado de Chuva, Baixa Umidade, Onda de Calor...),
severidade, início/fim e a lista de ÁREAS afetadas, que são MESORREGIÕES do IBGE.
O coletor cruza essas mesorregiões com a base oficial do IBGE (municípios -> mesorregião)
e grava uma ocorrência `escopo='clima'` por cidade monitorada, com validade (data_fim_local).

Cidades monitoradas (evita milhares de linhas por aviso):
  capitais + cidades com fontes ativas + cidades com população >= --min-pop (padrão 100 mil).

Uso:
  python scripts/ingest_inmet_alerts.py --dry-run --offline   # só baixa e mostra o cruzamento
  python scripts/ingest_inmet_alerts.py                       # grava no Supabase
"""

from __future__ import annotations

import argparse
import re
import sys
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from typing import Any

from radarbr_lib import (
    DEFAULT_USER_AGENT,
    SupabaseClient,
    build_dedup_fingerprint,
    clean_html,
    get_env,
    load_local_dev_vars,
    normalize_text,
    tz_from_name,
)
from seed_brazil_municipalities import fetch_ibge_municipalities, make_city_slug

INMET_RSS_URL = "https://apiprevmet3.inmet.gov.br/avisos/rss"
INMET_PUBLIC_LINK = "https://avisos.inmet.gov.br/{id}"
INMET_TZ = "America/Sao_Paulo"  # horários do INMET são publicados em horário de Brasília

SEVERITY_RANK = {"perigo potencial": 1, "perigo": 2, "grande perigo": 3}

_ROW_RE = re.compile(r"<th[^>]*>(.*?)</th>\s*<td[^>]*>(.*?)</td>", re.IGNORECASE | re.DOTALL)
_DT_RE = re.compile(r"(\d{4}-\d{2}-\d{2})[ T](\d{2}):(\d{2})")


def fetch_inmet_rss(url: str = INMET_RSS_URL, timeout: int = 30) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": DEFAULT_USER_AGENT, "Accept": "application/rss+xml"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def norm_area(name: str) -> str:
    """Normaliza nome de mesorregião para cruzamento (acentos, hífens e espaços)."""
    return re.sub(r"[\s\-]+", " ", normalize_text(name)).strip()


def inmet_evento_to_tipo(evento: str) -> str:
    """Mapeia o evento do INMET para o catálogo CLIMA_TYPES do RadarBR."""
    ev = normalize_text(evento)
    if "granizo" in ev:
        return "granizo"
    if any(k in ev for k in ("alagamento", "inundacao", "enchente")):
        return "alagamento"
    if "deslizamento" in ev:
        return "deslizamento"
    if any(k in ev for k in ("baixa umidade", "onda de calor", "calor", "seca", "estiagem")):
        return "calor_seca"
    if any(k in ev for k in ("tempestade", "chuva", "vendaval", "ventos", "ciclone")):
        return "temporal"
    return "outro_clima"  # geada, declínio de temperatura, onda de frio, ressaca...


def _split_dt(raw: str) -> tuple[str, str] | None:
    m = _DT_RE.search(raw or "")
    if not m:
        return None
    hh, mm = int(m.group(2)), int(m.group(3))
    if hh >= 24:  # o INMET publica "24:00" como fim do dia
        hh, mm = 23, 59
    return m.group(1), f"{hh:02d}:{mm:02d}"


def parse_inmet_rss(xml_bytes: bytes) -> list[dict[str, Any]]:
    """Extrai avisos do RSS do INMET (a descrição é uma tabela HTML com Status/Evento/Área...)."""
    root = ET.fromstring(xml_bytes)
    alerts: list[dict[str, Any]] = []
    for item in root.iter("item"):
        link = (item.findtext("link") or "").strip()
        alert_id = link.rstrip("/").rsplit("/", 1)[-1]
        if not alert_id.isdigit():
            continue
        fields = {
            normalize_text(clean_html(k)): clean_html(v).strip()
            for k, v in _ROW_RE.findall(item.findtext("description") or "")
        }
        inicio = _split_dt(fields.get("inicio", ""))
        fim = _split_dt(fields.get("fim", ""))
        if not inicio:
            continue
        # "Aviso para as Áreas: Oeste Catarinense, Serrana, ..." -> nomes originais (com acento, para exibição)
        area_txt = re.sub(r"^\s*aviso para as [aá]reas?\s*:\s*", "", fields.get("area", ""), flags=re.IGNORECASE)
        areas = [a.strip() for a in area_txt.split(",") if a.strip()]
        evento = fields.get("evento", "") or "Aviso meteorológico"
        severidade = fields.get("severidade", "")
        alerts.append({
            "alert_id": alert_id,
            "status": normalize_text(fields.get("status", "alert")),
            "evento": evento,
            "severidade": severidade,
            "severidade_rank": SEVERITY_RANK.get(normalize_text(severidade), 0),
            "tipo": inmet_evento_to_tipo(evento),
            "inicio_data": inicio[0],
            "inicio_hora": inicio[1],
            "fim_data": fim[0] if fim else inicio[0],
            "fim_hora": fim[1] if fim else "23:59",
            "descricao": fields.get("descricao", ""),
            "areas": areas,
            "link": INMET_PUBLIC_LINK.format(id=alert_id),
        })
    return alerts


def build_meso_index(ibge_munis: list[dict[str, Any]]) -> tuple[dict[str, str], dict[str, str]]:
    """Retorna (codigo_ibge -> mesorregião normalizada, slug -> mesorregião normalizada)."""
    by_code: dict[str, str] = {}
    by_slug: dict[str, str] = {}
    for m in ibge_munis:
        meso = norm_area(m.get("mesorregiao") or "")
        if not meso:
            continue
        by_code[str(m["codigo_ibge"])] = meso
        by_slug.setdefault(make_city_slug(m["nome"], m["uf"]), meso)
    return by_code, by_slug


def group_cities_by_meso(
    cities: list[dict[str, Any]],
    meso_by_code: dict[str, str],
    meso_by_slug: dict[str, str],
) -> dict[str, list[dict[str, Any]]]:
    out: dict[str, list[dict[str, Any]]] = {}
    for c in cities:
        meso = meso_by_code.get(str(c.get("codigo_ibge") or "")) or meso_by_slug.get(str(c.get("slug") or ""))
        if meso:
            out.setdefault(meso, []).append(c)
    return out


def _local_dt(data: str, hora: str, city_tz: str) -> tuple[str, str, str]:
    """Converte data/hora de Brasília para (data_hora_utc ISO, data_local, hora_local) no fuso da cidade."""
    src_tz, _ = tz_from_name(INMET_TZ)
    dst_tz, _ = tz_from_name(city_tz or INMET_TZ)
    dt = datetime.strptime(f"{data} {hora}", "%Y-%m-%d %H:%M").replace(tzinfo=src_tz)
    local = dt.astimezone(dst_tz)
    return (
        dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        local.strftime("%Y-%m-%d"),
        local.strftime("%H:%M"),
    )


def build_alert_rows(
    alerts: list[dict[str, Any]],
    cities_by_meso: dict[str, list[dict[str, Any]]],
) -> tuple[list[dict[str, Any]], dict[str, list[str]]]:
    """Gera uma ocorrência por (aviso, cidade). Retorna (linhas, áreas_sem_cidade_por_aviso)."""
    rows: dict[str, dict[str, Any]] = {}
    unmatched: dict[str, list[str]] = {}
    today_brt = datetime.now(tz_from_name(INMET_TZ)[0]).strftime("%Y-%m-%d")
    for a in alerts:
        if a["status"] in ("cancel", "cancelado"):
            continue
        if a["fim_data"] < today_brt:  # o RSS ainda lista alguns avisos já encerrados
            continue
        titulo = f"Aviso de {a['evento']}" + (f" · {a['severidade']}" if a["severidade"] else "") + " (INMET)"
        for area in a["areas"]:
            cities = cities_by_meso.get(norm_area(area))
            if not cities:
                unmatched.setdefault(a["alert_id"], []).append(area)
                continue
            for c in cities:
                slug = c["slug"]
                occ_id = f"inmet-{a['alert_id']}-{slug}"[:120]
                utc_iso, data_local, hora_local = _local_dt(a["inicio_data"], a["inicio_hora"], c.get("timezone") or INMET_TZ)
                _, fim_local, fim_hora = _local_dt(a["fim_data"], a["fim_hora"], c.get("timezone") or INMET_TZ)
                rows[occ_id] = {
                    "id": occ_id,
                    "city_slug": slug,
                    "escopo": "clima",
                    "esfera": "federal",
                    "tipo": a["tipo"],
                    "titulo": titulo[:280],
                    "resumo": (f"{a['descricao']} Área: {area}.")[:1000] or None,
                    "data_hora_utc": utc_iso,
                    "data_local": data_local,
                    "hora_local": hora_local,
                    "data_fim_local": fim_local,
                    "hora_fim_local": fim_hora,
                    "cidade_nome": c.get("nome") or "",
                    "uf": c.get("uf"),
                    "local_nome": None,
                    "bairro": "",
                    "endereco": "",
                    "lat": c.get("lat"),
                    "lng": c.get("lng"),
                    "precisao": "cidade",
                    "geo_fonte": "ibge",
                    "origem": "alerta_inmet",
                    "gratuito": None,
                    "gravidade": None,
                    "fonte_principal": "INMET — Avisos Meteorológicos",
                    "link_principal": a["link"],
                    # Inclui o id do aviso: dois avisos iguais no mesmo dia não podem colidir no índice de dedup
                    "dedup_fingerprint": build_dedup_fingerprint(slug, "clima", data_local, a["tipo"], "", f"inmet {a['alert_id']} {titulo}"),
                }
    return list(rows.values()), unmatched


def select_monitored_cities(
    all_cities: list[dict[str, Any]],
    sourced_slugs: set[str],
    min_pop: int,
) -> list[dict[str, Any]]:
    return [
        c for c in all_cities
        if c.get("capital") or c.get("slug") in sourced_slugs or int(c.get("populacao") or 0) >= min_pop
    ]


def main() -> int:
    parser = argparse.ArgumentParser(description="RadarBR — Alertas oficiais do INMET (escopo clima).")
    parser.add_argument("--min-pop", type=int, default=100_000, help="População mínima para receber alertas (além de capitais e cidades com fontes).")
    parser.add_argument("--dry-run", action="store_true", help="Não grava no Supabase.")
    parser.add_argument("--offline", action="store_true", help="Com --dry-run: usa só o IBGE (sem ler cidades do Supabase).")
    parser.add_argument("--worker-name", default="local-inmet", help="Nome do worker em ingestion_runs.")
    args = parser.parse_args()

    print("Baixando avisos do INMET...")
    alerts = parse_inmet_rss(fetch_inmet_rss())
    print(f"Avisos ativos: {len(alerts)}")

    print("Baixando municípios e mesorregiões do IBGE...")
    ibge = fetch_ibge_municipalities()
    meso_by_code, meso_by_slug = build_meso_index(ibge)

    sb: SupabaseClient | None = None
    if args.offline:
        if not args.dry_run:
            print("Erro: --offline só pode ser usado junto com --dry-run.", file=sys.stderr)
            return 1
        cities = [
            {"slug": make_city_slug(m["nome"], m["uf"]), "codigo_ibge": m["codigo_ibge"], "nome": m["nome"], "uf": m["uf"],
             "capital": False, "populacao": 0, "lat": None, "lng": None, "timezone": INMET_TZ}
            for m in ibge
        ]
    else:
        dev_vars = load_local_dev_vars()
        sb_url = get_env("SUPABASE_URL", dev_vars)
        sb_key = get_env("SUPABASE_SERVICE_ROLE_KEY", dev_vars)
        if not sb_url or not sb_key:
            print("Erro: defina SUPABASE_URL e SUPABASE_SERVICE_ROLE_KEY (ou use --dry-run --offline).", file=sys.stderr)
            return 1
        sb = SupabaseClient(sb_url, sb_key)
        all_cities = sb.get(
            "/rest/v1/cities?select=slug,codigo_ibge,nome,uf,capital,populacao,lat,lng,timezone"
            "&ativa=eq.true&limit=6000"
        ) or []
        src_rows = sb.get("/rest/v1/sources?select=city_slug&ativa=eq.true&city_slug=not.is.null&limit=10000") or []
        sourced = {r["city_slug"] for r in src_rows if r.get("city_slug")}
        cities = select_monitored_cities(all_cities, sourced, args.min_pop)

    cities_by_meso = group_cities_by_meso(cities, meso_by_code, meso_by_slug)
    rows, unmatched = build_alert_rows(alerts, cities_by_meso)
    cancelled = [a["alert_id"] for a in alerts if a["status"] in ("cancel", "cancelado")]
    unmatched_names = sorted({n for names in unmatched.values() for n in names})
    print(
        f"Cidades monitoradas: {len(cities)} | ocorrências geradas: {len(rows)} | "
        f"áreas sem cidade monitorada: {len(unmatched_names)} | cancelados: {len(cancelled)}"
    )

    if args.dry_run:
        for r in rows[:8]:
            print(f"  + [{r['tipo']}] {r['city_slug']} | {r['data_local']} → {r['data_fim_local']} | {r['titulo'][:80]}")
        if unmatched_names:
            print("  Áreas sem cidade:", ", ".join(unmatched_names[:25]))
        return 0

    assert sb is not None
    run_id = None
    status = "ok"
    try:
        created = sb.post("/rest/v1/ingestion_runs", {"worker_name": args.worker_name, "regiao": "brasil", "escopo": "clima", "status": "running"})
        if isinstance(created, list) and created:
            run_id = created[0].get("run_id")
    except Exception:
        pass
    try:
        if rows:
            sb.upsert("occurrences", "id", rows)
        for alert_id in cancelled:
            sb.request(f"/rest/v1/occurrences?id=like.inmet-{alert_id}-*", method="DELETE")
    except Exception as exc:
        status = "error"
        print(f"Erro ao gravar no Supabase: {str(exc)[:300]}", file=sys.stderr)
        raise
    finally:
        if run_id:
            try:
                sb.patch(
                    f"/rest/v1/ingestion_runs?run_id=eq.{run_id}",
                    {
                        "status": status,
                        "finished_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                        "itens_lidos": len(alerts),
                        "itens_llm": 0,
                        "novos": len(rows),
                        "duplicados": 0,
                        "erros_json": [f"Áreas sem cidade: {', '.join(unmatched_names[:20])}"] if unmatched_names else [],
                    },
                )
            except Exception:
                pass
    print(f"Concluído [{status}] | ocorrências gravadas: {len(rows)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
