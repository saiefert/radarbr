#!/usr/bin/env python3
"""
RadarBR — Worker de Coleta Automática (Crimes, PC/PM/PF, Trânsito, Eventos, Serviços & Clima).

Pipeline 100% gratuito (Python stdlib + Supabase privado + Groq/Gemini Free + OSM/Google):
  1. Carrega cidades e fontes ativas de `public.sources` (filtrado por região/cidade/escopo).
  2. Faz download de feeds RSS/Atom respeitando `etag` e `last_modified` (HTTP 304).
  3. Deduplica contra ocorrências recentes do Supabase antes de acionar LLM.
  4. Filtra ruído por palavras-chave + opcional `filter_city` em feeds estaduais.
  5. Classifica e extrai bairro/endereço/categoria em lotes via Groq Free -> Gemini Free -> Heurística.
  6. Geocodifica em 4 camadas (Cache -> Bairros -> OSM/Nominatim -> Google c/ trava mensal).
  7. Grava `occurrences` + `occurrence_sources` + telemetria em `ingestion_runs`.

Uso:
  python scripts/ingest_worker.py --cidade campo-grande-ms --dry-run --no-llm --no-osm
  python scripts/ingest_worker.py --regiao centro-oeste --escopo crime
  python scripts/ingest_worker.py --escopo pf
  python scripts/ingest_worker.py --regiao sul --escopo evento
  python scripts/ingest_worker.py --regiao sudeste --escopo servicos
  python scripts/ingest_worker.py --regiao sul --escopo clima
"""

from __future__ import annotations

import argparse
import gzip
import re
import sys
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
import zlib
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
from typing import Any

from category_rules import decisive_classify_item
from location_engine import extract_address
from radarbr_lib import (
    DEFAULT_USER_AGENT,
    JOB_CACHE_DIR,
    REGIONS_IN_PARALLEL,
    SCOPE_TOKEN_SHARE,
    LayeredGeocoder,
    LLMClassifier,
    SupabaseClient,
    build_dedup_fingerprint,
    build_occurrence_id,
    clean_html,
    event_name_keys,
    extract_venue,
    get_env,
    is_roundup_title,
    load_cached_cities,
    load_cached_sourced_city_slugs,
    load_local_dev_vars,
    load_run_budget,
    normalize_text,
    parse_pub_date,
    passes_prefilter,
    read_json_gz_cache,
    write_json_gz_cache,
)


def _strip_ns(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].lower() if "}" in tag else tag.lower()


def _child_text(elem: ET.Element, *names: str) -> str:
    wanted = set(names)
    for child in elem:
        if _strip_ns(child.tag) in wanted:
            if child.text and child.text.strip():
                return child.text.strip()
            href = child.attrib.get("href")
            if href:
                return href.strip()
    return ""


GNEWS_MIN_INTERVAL = 1.2  # s entre buscas no Google News: em rajada ele responde 429
GNEWS_RETRIES = 2
_last_gnews_at = 0.0


def is_rate_limited(exc: BaseException) -> bool:
    return isinstance(exc, urllib.error.HTTPError) and exc.code in (429, 503)


def fetch_feed(
    url: str,
    etag: str | None = None,
    last_modified: str | None = None,
    timeout: int = 20,
) -> tuple[int, bytes, str | None, str | None]:
    """Busca o feed; no Google News espaça as requisições e repete 429/503 respeitando o Retry-After."""
    global _last_gnews_at
    is_gnews = "news.google.com" in url
    for attempt in range(GNEWS_RETRIES + 1 if is_gnews else 1):
        if is_gnews:
            wait = GNEWS_MIN_INTERVAL - (time.monotonic() - _last_gnews_at)
            if wait > 0:
                time.sleep(wait)
            _last_gnews_at = time.monotonic()
        try:
            return _fetch_feed_once(url, etag, last_modified, timeout)
        except urllib.error.HTTPError as exc:
            if not is_gnews or not is_rate_limited(exc) or attempt >= GNEWS_RETRIES:
                raise
            try:
                retry_after = float(exc.headers.get("Retry-After") or 0)
            except (TypeError, ValueError):
                retry_after = 0.0
            time.sleep(min(30.0, retry_after or 8.0 * (attempt + 1)))
    raise RuntimeError("fetch_feed: tentativas esgotadas")  # inalcançável


DIRECT_FETCH_WORKERS = 12


def prefetch_direct_feeds(sources: list[dict[str, Any]], args: argparse.Namespace) -> dict[Any, tuple[bool, Any]]:
    """Baixa em paralelo os feeds que não são do Google News (cada um é de um site diferente).
    {source_id: (True, (status, bytes, etag, last_modified)) | (False, exceção)}."""
    jobs: dict[Any, tuple[str, str | None, str | None]] = {}
    for src in sources:
        if "news.google.com" in src["url"]:
            continue
        cfg = src.get("config_json") or {}
        use_cache = not args.ignore_etag and not shares_feed_cache(
            str(cfg.get("target_escopo") or "crime"), args.escopo
        )
        jobs[src["id"]] = (
            src["url"],
            src.get("etag") if use_cache else None,
            src.get("last_modified") if use_cache else None,
        )
    results: dict[Any, tuple[bool, Any]] = {}
    if not jobs:
        return results
    with ThreadPoolExecutor(max_workers=DIRECT_FETCH_WORKERS) as pool:
        futures = {pool.submit(fetch_feed, url, etag, lm): sid for sid, (url, etag, lm) in jobs.items()}
        for fut in as_completed(futures):
            try:
                results[futures[fut]] = (True, fut.result())
            except Exception as exc:  # o laço principal registra a falha da fonte
                results[futures[fut]] = (False, exc)
    return results


def _fetch_feed_once(
    url: str,
    etag: str | None,
    last_modified: str | None,
    timeout: int,
) -> tuple[int, bytes, str | None, str | None]:
    headers = {
        "User-Agent": DEFAULT_USER_AGENT,
        "Accept": "application/rss+xml, application/atom+xml, application/xml, text/xml;q=0.9, */*;q=0.8",
    }
    if etag:
        headers["If-None-Match"] = etag
    if last_modified:
        headers["If-Modified-Since"] = last_modified

    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
            if resp.headers.get("Content-Encoding", "").lower() == "gzip" or raw[:2] == b"\x1f\x8b":
                raw = gzip.decompress(raw)
            return (
                resp.status,
                raw,
                resp.headers.get("ETag"),
                resp.headers.get("Last-Modified"),
            )
    except urllib.error.HTTPError as exc:
        if exc.code == 304:
            return 304, b"", etag, last_modified
        raise


def parse_rss_or_atom(xml_bytes: bytes, source_name: str, tz_name: str, limit: int = 15) -> list[dict[str, Any]]:
    if not xml_bytes:
        return []
    try:
        root = ET.fromstring(xml_bytes)
    except ET.ParseError:
        # Tenta recuperar XML com caracteres inválidos comuns em feeds brasileiros
        cleaned = re.sub(rb"[\x00-\x08\x0b\x0c\x0e-\x1f]", b"", xml_bytes)
        root = ET.fromstring(cleaned)

    entries: list[ET.Element] = []
    for elem in root.iter():
        tag = _strip_ns(elem.tag)
        if tag in ("item", "entry"):
            entries.append(elem)
            if len(entries) >= limit:
                break

    parsed: list[dict[str, Any]] = []
    for elem in entries:
        raw_title = clean_html(_child_text(elem, "title"))
        link = _child_text(elem, "link", "guid")
        if not raw_title or not link.startswith("http"):
            continue

        raw_desc = clean_html(_child_text(elem, "description", "summary", "content"))
        raw_pub = _child_text(elem, "pubdate", "published", "updated", "date")
        pub_source = clean_html(_child_text(elem, "source"))
        # Feeds WordPress trazem a matéria completa em <content:encoded>: usado só para extrair o LOCAL do evento
        texto = clean_html(_child_text(elem, "encoded"))[:6000]
        # Google News informa o portal de origem em <source url="https://portal...">
        source_url = ""
        for child in elem:
            if _strip_ns(child.tag) == "source":
                source_url = (child.attrib.get("url") or "").strip()
                break

        # Google News inclui " - Nome do Portal" no fim do título
        titulo = raw_title
        if pub_source and titulo.endswith(f" - {pub_source}"):
            titulo = titulo[: -(len(pub_source) + 3)].strip()
        elif " - " in titulo and len(titulo.rsplit(" - ", 1)[1]) <= 40:
            maybe_title, maybe_pub = titulo.rsplit(" - ", 1)
            if not pub_source:
                pub_source = maybe_pub.strip()
            titulo = maybe_title.strip()

        fonte = pub_source or source_name
        raw_desc = strip_rss_boilerplate(raw_desc)
        # Evita resumo duplicado com o próprio título
        if normalize_text(raw_desc).startswith(normalize_text(titulo)[:45]):
            raw_desc = ""

        data_hora_utc, data_local, hora_local = parse_pub_date(raw_pub, tz_name)
        parsed.append(
            {
                "titulo": titulo[:280],
                "resumo": raw_desc[:600],
                "link": link[:600],
                "fonte": fonte[:140],
                "data_hora_utc": data_hora_utc,
                "data_local": data_local,
                "hora_local": hora_local,
                "texto": texto,
                "source_url": source_url[:300] if source_url.startswith("http") else "",
            }
        )
    return parsed


# Corte de água/luz e interdição costumam listar os bairros na matéria ("veja os bairros afetados"), mas o resumo do
# RSS corta a lista: procuramos os bairros conhecidos da cidade no texto completo (sem LLM).
AFFECTED_AREA_TIPOS = {"falta_agua", "falta_energia", "interdicao"}
_STREET_BEFORE = re.compile(
    r"\b(?:rua|r\.|avenida|av\.|travessa|tv\.|alameda|al\.|rodovia|rod\.|estrada|pra[cç]a|viaduto|ponte)\s+(?:d[aeo]s?\s+)?$",
    re.I,
)
_BODY_CUT = re.compile(
    r"\b(?:leia (?:tamb[eé]m|mais)|veja (?:tamb[eé]m|mais)|mat[eé]rias? relacionadas?|mais lidas)\b", re.I
)
_LONGER_PROPER_NOUN = re.compile(r"\s+d[aeo]s?\s+[A-Z]")


def _deaccent(text: str) -> str:
    """Tira acentos sem mudar o tamanho do texto (posições continuam batendo com o original)."""
    nfd = unicodedata.normalize("NFD", unicodedata.normalize("NFC", text))
    return "".join(c for c in nfd if not unicodedata.combining(c))


def extract_affected_neighbourhoods(
    text: str, entries: list[tuple[str, str]], city_name: str = "", limit: int = 60
) -> list[str]:
    """Bairros conhecidos da cidade citados no texto, na ordem em que aparecem (nome de exibição, sem repetir).
    O nome mais longo ganha ("Jardim América" antes de "América"); exige maiúscula (nome próprio); ignora rua com
    nome de bairro ("Rua Bahia"), palavra solta que abre nome maior ("Centro de Saúde") e o que vem depois de
    "Leia também"."""
    plain = _deaccent(_BODY_CUT.split(text or "", 1)[0])
    low = plain.lower()
    taken = bytearray(len(plain))
    city = normalize_text(city_name)
    first_pos: dict[str, int] = {}
    for norm, disp in entries:
        if len(norm) < 4 or norm == city or norm in STATE_NAME_NORMS:  # "Santa Catarina" é o estado, não o bairro
            continue
        words = norm.split()
        pattern = r"(?<![a-z0-9])" + r"[\s\-]+".join(re.escape(w) for w in words) + r"(?![a-z0-9])"
        for m in re.finditer(pattern, low):
            s, e = m.span()
            if any(taken[s:e]) or not (plain[s].isupper() or plain[s].isdigit()):
                continue
            if _STREET_BEFORE.search(low[max(0, s - 25) : s]):
                continue
            if len(words) == 1 and _LONGER_PROPER_NOUN.match(plain[e : e + 8]):
                continue
            taken[s:e] = b"\x01" * (e - s)
            first_pos.setdefault(disp, s)
    return [d for d, _ in sorted(first_pos.items(), key=lambda kv: kv[1])][:limit]


class PublisherArticleResolver:
    """Busca o TEXTO COMPLETO de uma matéria para extrair o local do evento, sem LLM.

    Links do Google News (news.google.com/rss/articles/...) não levam direto à matéria. Em vez de
    "desembrulhar" o link, lemos o feed WordPress do próprio portal (<source url> + /feed/), que costuma
    trazer a matéria inteira em <content:encoded>, e achamos a mesma notícia pelo título.
    Um download por portal por execução (cache), com limites de tamanho e de quantidade."""

    def __init__(self, tz_name: str = "America/Sao_Paulo", max_feeds: int = 25, timeout: int = 12) -> None:
        self.tz_name = tz_name
        self.max_feeds = max_feeds
        self.timeout = timeout
        self._feeds: dict[str, list[dict[str, Any]]] = {}
        self.feeds_fetched = 0

    @staticmethod
    def _base(url: str) -> str:
        parts = urllib.parse.urlsplit(url)
        if parts.scheme not in ("http", "https") or not parts.netloc:
            return ""
        return f"{parts.scheme}://{parts.netloc}"

    def _publisher_items(self, base: str) -> list[dict[str, Any]]:
        if base in self._feeds:
            return self._feeds[base]
        items: list[dict[str, Any]] = []
        if self.feeds_fetched < self.max_feeds:
            self.feeds_fetched += 1
            try:
                status, xml_bytes, _, _ = fetch_feed(f"{base}/feed/", timeout=self.timeout)
                if status == 200 and xml_bytes:
                    items = parse_rss_or_atom(xml_bytes, base, self.tz_name, limit=60)
            except Exception:
                items = []  # portal sem feed WordPress: segue sem texto completo
        self._feeds[base] = items
        return items

    @staticmethod
    def _same_article(short_title: str, full_title: str) -> bool:
        a = normalize_text(short_title).rstrip(".… ").strip()
        b = normalize_text(full_title)
        if len(a) >= 25 and b.startswith(a):
            return True  # título truncado pelo Google News ("...apenas no...")
        ta, tb = title_tokens(short_title), title_tokens(full_title)
        return bool(ta and tb) and len(ta & tb) / len(ta | tb) >= 0.6

    def article_text(self, item: dict[str, Any], candidate_bases: list[str] | None = None) -> str:
        if item.get("texto"):
            return item["texto"]
        bases = []
        for url in [item.get("source_url") or "", item.get("link") or ""] + list(candidate_bases or []):
            base = self._base(url)
            if base and "news.google.com" not in base and base not in bases:
                bases.append(base)
        for base in bases:
            for cand in self._publisher_items(base):
                if cand.get("texto") and self._same_article(item.get("titulo", ""), cand["titulo"]):
                    return cand["texto"]
        return ""


def source_in_rotation(src: dict[str, Any], hour_utc: int) -> bool:
    """Fontes com `rotacao_horas: N` (cidades populosas não-capitais) entram 1 hora a cada N, em grupos
    estáveis por cidade: espalha as ~2.600 buscas no Google News em vez de disparar todas a cada hora."""
    n = int((src.get("config_json") or {}).get("rotacao_horas") or 1)
    if n <= 1:
        return True
    return zlib.crc32(str(src.get("city_slug") or "").encode("utf-8")) % n == hour_utc % n


def source_matches_scope(src: dict[str, Any], wanted_escopo: str) -> bool:
    cfg = src.get("config_json") or {}
    target = str(cfg.get("target_escopo") or "").lower()
    src_escopo = str(src.get("escopo") or "").lower()

    if wanted_escopo == "all":
        return True
    if wanted_escopo == "pf":
        return src_escopo in ("pf", "prf") or src.get("city_slug") is None
    if wanted_escopo == "evento":
        return target == "evento" or src_escopo in ("cultura", "esporte", "prefeitura")
    if wanted_escopo == "transito":
        return target in ("transito", "mixed")
    if wanted_escopo == "crime":
        return target in ("crime", "mixed") or src_escopo in ("pc", "pm", "ssp")
    # Feeds RSS diretos "mixed" (ex.: O Diário de Maringá, CBN, G1 estadual) também noticiam desligamentos,
    # falta d'água e temporais. Buscas Google News "mixed" não entram: suas queries são de crime/trânsito.
    is_direct_mixed = target == "mixed" and str(src.get("tipo_coleta") or "").lower() == "rss"
    if wanted_escopo == "servicos":
        return target == "servicos" or src_escopo in ("energia", "agua", "obras") or is_direct_mixed
    if wanted_escopo == "clima":
        return target == "clima" or src_escopo == "defesa_civil" or is_direct_mixed
    return True


SPECIFIC_ESCOPOS = ("crime", "transito", "evento", "servicos", "clima")


def effective_escopo_for_source(target_escopo: str, run_escopo: str) -> str:
    """Fonte "mixed" numa execução de escopo específico usa as palavras-chave DAQUELE escopo no pré-filtro
    (só manda à LLM o que pode ser aproveitado nesta execução)."""
    if target_escopo == "mixed" and run_escopo in SPECIFIC_ESCOPOS:
        return run_escopo
    return target_escopo


def shares_feed_cache(target_escopo: str, run_escopo: str) -> bool:
    """Fontes "mixed" são lidas por várias execuções na mesma hora (crime, trânsito, serviços, clima).
    Se a primeira salvasse o ETag, as seguintes receberiam HTTP 304 e pulariam o feed inteiro."""
    return target_escopo == "mixed" and run_escopo != "all"


def default_max_age_days(run_escopo: str) -> int:
    """Buscas com site: no Google News ignoram when:Nd e devolvem matérias antigas; avisos de serviço e clima
    só interessam enquanto recentes."""
    return 7 if run_escopo in ("servicos", "clima") else 0


def sort_cities_by_priority(cities: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Ordena cidades na ordem oficial: Capitais mais populosas primeiro, depois cidades mais populosas."""
    return sorted(
        cities,
        key=lambda c: (
            0 if c.get("capital") else 1,
            -int(c.get("populacao") or 0),
            str(c.get("nome") or ""),
        ),
    )


def match_city_from_text(text: str, cities_by_slug: dict[str, dict[str, Any]]) -> dict[str, Any] | None:
    """Resolve cidade mencionada em texto contra qualquer município (com desambiguação por UF e população)."""
    norm = f" {normalize_text(text)} "
    candidates: list[dict[str, Any]] = []
    for city in cities_by_slug.values():
        cname = normalize_text(city["nome"])
        if len(cname) >= 4 and f" {cname} " in norm:
            candidates.append(city)
    if not candidates:
        return None
    if len(candidates) == 1:
        return candidates[0]

    # 1. Desambiguação explícita por UF citada próxima ao nome (ex.: "Campo Grande - AL", "Campo Grande/MS", "Bonito (PE)")
    for city in candidates:
        uf = str(city.get("uf") or "").strip().lower()
        cname = normalize_text(city["nome"])
        if uf and re.search(rf"\b{re.escape(cname)}\s*[-/,()\s]+\s*{re.escape(uf)}\b", norm):
            return city

    # 2. Se nenhuma UF explícita, prioriza nome mais longo, depois Capital mais populosa -> Cidade mais populosa
    candidates.sort(
        key=lambda c: (
            -len(normalize_text(c["nome"])),
            0 if c.get("capital") else 1,
            -int(c.get("populacao") or 0),
        )
    )
    return candidates[0]


def needs_city_mention(src: dict[str, Any]) -> bool:
    """Busca aberta no Google News por cidade (sem `site:` de portal local): o resultado pode ser de outro lugar
    (a busca por "São Paulo" traz matéria de Cuiabá que cita a "Polícia Militar" de SP no rodapé)."""
    cfg = src.get("config_json") or {}
    return (
        src.get("city_slug") is not None
        and str(src.get("tipo_coleta") or "").lower() == "gnews_rss"
        and not cfg.get("domains")
    )


_RSS_BOILERPLATE_RE = re.compile(
    r"(?:"
    r"\bOriginalmente publicado em\b"
    r"|\bConte[uú]do original de\b"
    r"|\bPublicado originalmente em\b"
    r"|\bThe post\b.+\bappeared first on\b"
    r"|\bO post\b.+\bapareceu primeiro em\b"
    r"|\bThe post\b[^.]{0,160}$"
    r"|\bLeia mais\s*[»>]"
    r"|\bContinue lendo\b"
    r").*$",
    re.I | re.S,
)


def strip_rss_boilerplate(text: str) -> str:
    """Remove rodapés automáticos de RSS (ex.: 'Originalmente publicado em ... Jornal de Campo Grande')
    para que o nome do portal não engane o detector de cidade nem suje o resumo."""
    return _RSS_BOILERPLATE_RE.sub("", text or "").strip(" \t\r\n·|,-–—…")


def text_mentions_city_name(text: str, city: dict[str, Any]) -> bool:
    """A cidade (nome inteiro, fora de um nome maior como 'São Paulo do Potengi') é citada."""
    norm = f" {normalize_text(strip_rss_boilerplate(text))} "
    cname = normalize_text(city["nome"])
    return bool(re.search(rf" {re.escape(cname)} (?!(?:do|da|de|dos|das) )", norm))


def text_mentions_city(text: str, city: dict[str, Any], neighborhood_names: list[str]) -> bool:
    """A cidade (nome inteiro, fora de um nome maior como "São Paulo do Potengi") ou um bairro dela é citado."""
    cleaned = strip_rss_boilerplate(text)
    if text_mentions_city_name(cleaned, city):
        return True
    norm = f" {normalize_text(cleaned)} "
    return any(len(n) >= 5 and f" {n} " in norm for n in neighborhood_names)


# --- Outro município citado (nome próprio, sem palavras comuns nem nomes de estado) -------------------------
UF_NAMES = {
    "AC": "Acre",
    "AL": "Alagoas",
    "AM": "Amazonas",
    "AP": "Amapá",
    "BA": "Bahia",
    "CE": "Ceará",
    "DF": "Distrito Federal",
    "ES": "Espírito Santo",
    "GO": "Goiás",
    "MA": "Maranhão",
    "MG": "Minas Gerais",
    "MS": "Mato Grosso do Sul",
    "MT": "Mato Grosso",
    "PA": "Pará",
    "PB": "Paraíba",
    "PE": "Pernambuco",
    "PI": "Piauí",
    "PR": "Paraná",
    "RJ": "Rio de Janeiro",
    "RN": "Rio Grande do Norte",
    "RO": "Rondônia",
    "RR": "Roraima",
    "RS": "Rio Grande do Sul",
    "SC": "Santa Catarina",
    "SE": "Sergipe",
    "SP": "São Paulo",
    "TO": "Tocantins",
}
# Nomes de cidade que são palavras comuns: sozinhos não provam que a matéria é de lá
WEAK_CITY_NAMES = {
    "natal",
    "vitoria",
    "palmas",
    "bonito",
    "esperanca",
    "aurora",
    "liberdade",
    "paraiso",
    "gloria",
    "serra",
    "salto",
    "formosa",
    "alvorada",
    "paulista",
    "trindade",
    "passos",
    "santos",
    "franca",
    "patos",
    "barreiras",
    "cruz",
    "central",
    "independencia",
    "uniao",
    "progresso",
    "porto",
    "santa maria",
    "sao jose",
    "campinas",
    "estrela",
    "triunfo",
    "vista alegre",
    "boa vista",
    "lagoa",
    "lajes",
    "brasil",
    "fortaleza",
    "feliz natal",
    "registro",
    "mata",
    "paranaiba",
    "planalto",
    "pinhal",
    "colina",
    "ribeirao",
    "cachoeira",
    "rio negro",
    # Bairro ("Jardim dos Estados"), praia ("Barra da Tijuca"), patente ("Capitão"), time ("Palmeiras") e sobrenomes
    "jardim",
    "barra",
    "capitao",
    "palmeiras",
    "castro",
}
# Cidades relevantes cujo nome também é palavra comum: sozinhas ("Natal Iluminado") não provam lugar,
# mas com preposição locativa explícita ("Chacina em Natal", "em Fortaleza", "em Bonito") ou UF ("Natal-RN") sim.
LOCATIVE_ONLY_CITIES = {
    "natal",
    "vitoria",
    "palmas",
    "fortaleza",
    "campinas",
    "santos",
    "boa vista",
    "bonito",
    "santa maria",
    "sao jose",
    "franca",
    "barreiras",
    "patos",
    "passos",
    "alvorada",
    "formosa",
    "trindade",
    "paranaiba",
    "rio negro",
    "registro",
}
# Município com nome de estado (Paraná-RN, Mato Grosso-PB, Tocantins-MG, Amazonas...) não prova nada
STATE_NAME_NORMS = {normalize_text(n) for n in UF_NAMES.values()}
# Macrorregiões do país citadas em manchetes regionais ("tempestades na Região Sul")
MACRO_REGIONS = {
    "regiao norte": "norte",
    "regiao nordeste": "nordeste",
    "regiao centro-oeste": "centro-oeste",
    "regiao centro oeste": "centro-oeste",
    "regiao sudeste": "sudeste",
    "regiao sul": "sul",
}


# "Cidade Monções", "Jardim das Vertentes", "Alto Tietê", "Rodovia Raposo Tavares": bairro/região/via, não município
PLACE_PREFIX = re.compile(
    r"(?:Jardim|Vila|Parque|Cidade|Bairro|Conjunto|Residencial|Loteamento|Alto|Baixo|Vale|Rio|Rua|Avenida|Av\.|"
    r"Rodovia|Estrada|Praça|Largo|Morro|Ponte|Lagoa|Distrito|Setor|Núcleo|Chácara|Sítio|Fazenda|Escola|Hospital|"
    r"Terminal|Estação|Shopping|Igreja|Paróquia)\s+(?:d[aeo]s?\s+)?$",
    re.I,
)
# Rua com nome de cidade citada sem "Rua" ("cruzamento da Maracaju com a 14 de Julho", "na Corumbá com a Ceará"):
# município não leva artigo feminino ("em Corumbá"), rua leva
STREET_ARTICLE = re.compile(r"(?:(?<![\wÀ-ÿ])(?:na|da|pela|à)|com a|até a)\s+$", re.I)
LOCATIVE_BEFORE = re.compile(r"(?<![\wÀ-ÿ])(?:em|cidade de|munic[ií]pio de)\s+$", re.I)
EXTENDED_PROPER_AFTER = re.compile(r"^\s+(?:d[aeo]s?\s+[A-ZÀ-Ý]|Dumont\b)")


def is_weak_city_name(norm: str) -> bool:
    return norm in WEAK_CITY_NAMES or any(f" {norm} " in f" {st} " for st in STATE_NAME_NORMS)


def other_macro_region_cited(text: str, current: dict[str, Any]) -> bool:
    """True quando o texto cita explicitamente outra macrorregião ('na Região Sul') diferente da cidade."""
    cur_reg = str(current.get("regiao") or "").strip().lower()
    if not cur_reg:
        return False
    norm = f" {normalize_text(strip_rss_boilerplate(text))} "
    for label, reg in MACRO_REGIONS.items():
        if reg != cur_reg and f" {label} " in norm:
            return True
    return False


def build_city_token_index(cities: Iterable[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    """Índice da primeira palavra normalizada de cada município -> cidades (evita varrer 5.570 cidades por item)."""
    index: dict[str, list[dict[str, Any]]] = {}
    for c in cities:
        if "_norm" not in c:
            c["_norm"] = normalize_text(c["nome"])
        norm = c["_norm"]
        if len(norm) < 4:
            continue
        first = norm.split(" ", 1)[0]
        index.setdefault(first, []).append(c)
    return index


def other_city_cited(
    title: str,
    text: str,
    current: dict[str, Any],
    cities: Iterable[dict[str, Any]],
    current_neighborhoods: Iterable[str] = (),
    city_index: dict[str, list[dict[str, Any]]] | None = None,
) -> dict[str, Any] | None:
    """Município (diferente do atual) escrito como nome próprio no título/resumo.
    Desempate: nome mais longo > UF explícita > mesma UF da cidade atual > capital > população."""
    cleaned = strip_rss_boilerplate(text)
    norm_text = f" {normalize_text(cleaned)} "
    cur_norm = normalize_text(current.get("nome") or "")
    cur_uf = str(current.get("uf") or "").strip().upper()
    home_nb = {normalize_text(n) for n in current_neighborhoods if n}

    best: dict[str, Any] | None = None
    best_score: tuple[int, int, int, int, int] = (-1, -1, -1, -1, -1)

    if city_index is not None:
        pool: Iterable[dict[str, Any]] = (c for tok in set(norm_text.split()) for c in city_index.get(tok, ()))
    else:
        pool = cities

    for c in pool:
        if "_norm" not in c:
            c["_norm"] = normalize_text(c["nome"])
        norm = c["_norm"]
        if f" {norm} " not in norm_text:  # filtro rápido antes da regex com maiúscula
            continue
        # A própria cidade e as homônimas de outra UF ("Campo Grande"-AL numa matéria de Campo Grande-MS)
        if c["slug"] == current["slug"] or norm == cur_norm:
            continue
        if len(norm) < 4:
            continue
        is_state_name = any(f" {norm} " in f" {st} " for st in STATE_NAME_NORMS)
        if is_state_name:
            continue
        is_home_nb = norm in home_nb
        needs_locative = norm in WEAK_CITY_NAMES
        if needs_locative and (norm not in LOCATIVE_ONLY_CITIES or is_home_nb):
            continue

        name = c["nome"]
        uf = str(c.get("uf") or "").strip().upper()
        found = False
        explicit_uf = False
        for m in re.finditer(rf"(?<![\wÀ-ÿ'’]){re.escape(name)}(?![\wÀ-ÿ'’])", cleaned):
            before = cleaned[max(0, m.start() - 25) : m.start()]
            after = cleaned[m.end() : m.end() + 25]
            if PLACE_PREFIX.search(before) or STREET_ARTICLE.search(before):
                continue
            has_uf = bool(uf and re.match(rf"^\s*[-/,(\s]\s*{re.escape(uf)}\b", after))
            # Bairro da própria cidade com nome de outro município (ex.: "Nova Lima", "Amambai" em Campo Grande;
            # "Pinheiros" em SP) só conta como outra cidade se trouxer UF diferente explícita ("Nova Lima/MG")
            if is_home_nb and not (has_uf and uf != cur_uf):
                continue
            if needs_locative:
                if EXTENDED_PROPER_AFTER.match(after):
                    continue
                if not LOCATIVE_BEFORE.search(before) and not has_uf:
                    continue
            found = True
            if has_uf:
                explicit_uf = True
                break
        if not found:
            continue

        score = (
            len(norm),
            1 if explicit_uf else 0,
            1 if (cur_uf and uf == cur_uf) else 0,
            1 if c.get("capital") else 0,
            int(c.get("populacao") or 0),
        )
        if score > best_score:
            best = c
            best_score = score
    return best


def resolve_direct_feed_city(
    src: dict[str, Any],
    city: dict[str, Any] | None,
    text: str,
    cities_by_slug: dict[str, dict[str, Any]],
    neighborhoods_of: Any,
    *,
    summary: str = "",
    city_index: dict[str, list[dict[str, Any]]] | None = None,
) -> dict[str, Any] | None:
    """Cidade de uma matéria de feed local/curado (config_json.cidades ou city_slug da fonte).
    None = não dá para atribuir com segurança (descartar).
    Prioridade:
    1. Nome explícito de uma cidade do veículo no título -> vai para ela.
    2. Outro município citado no título -> descarta (mesmo que o resumo/rodapé cite a cidade ou 'Centro').
    3. Nome explícito no resumo limpo (sem rodapé de RSS) -> vai para ela.
    4. Outro município citado no resumo limpo -> descarta.
    5. Bairro de uma cidade do veículo -> vai para ela.
    6. Veículo regional (3+ cidades) ou com config_json.exige_citacao: sem citação, descarta.
    7. Jornal local sem outro município/macrorregião conflitante -> fica na cidade dele."""
    cfg = src.get("config_json") or {}
    slugs = [s for s in (cfg.get("cidades") or []) if s in cities_by_slug]
    if not slugs and city is not None and city.get("slug") in cities_by_slug:
        slugs = [city["slug"]]
    if not slugs:
        return city

    title_clean = strip_rss_boilerplate(text)
    summary_clean = strip_rss_boilerplate(summary)
    full_clean = f"{title_clean} {summary_clean}".strip()
    home = cities_by_slug[slugs[0]]
    home_nbs = neighborhoods_of(home["slug"])

    # 1. Título cita explicitamente o nome de uma das cidades do veículo
    for slug in slugs:
        if text_mentions_city_name(title_clean, cities_by_slug[slug]):
            return cities_by_slug[slug]

    # 2. Título cita outro município: não pode ser sobrescrito por rodapé ou bairro genérico ('Centro')
    other_title = other_city_cited(title_clean, title_clean, home, cities_by_slug.values(), home_nbs, city_index)
    if other_title:
        return other_title if other_title["slug"] in slugs else None

    # 3. Resumo limpo cita explicitamente o nome de uma das cidades do veículo
    if summary_clean:
        for slug in slugs:
            if text_mentions_city_name(summary_clean, cities_by_slug[slug]):
                return cities_by_slug[slug]

    # 4. Resumo limpo cita outro município
    if summary_clean:
        other_full = other_city_cited(title_clean, full_clean, home, cities_by_slug.values(), home_nbs, city_index)
        if other_full:
            return other_full if other_full["slug"] in slugs else None

    # 5. Sem conflito de outro município: bairro citado atribui a cidade
    for slug in slugs:
        if text_mentions_city(full_clean, cities_by_slug[slug], neighborhoods_of(slug)):
            return cities_by_slug[slug]

    if len(slugs) >= 3 or cfg.get("exige_citacao"):
        return None
    if other_macro_region_cited(full_clean, home):
        return None
    return home


PT_STOPWORDS = {
    "para",
    "pelo",
    "pela",
    "pelos",
    "pelas",
    "com",
    "sem",
    "sob",
    "sobre",
    "entre",
    "apos",
    "antes",
    "durante",
    "contra",
    "desde",
    "onde",
    "como",
    "mais",
    "menos",
    "muito",
    "esta",
    "este",
    "esse",
    "essa",
    "isso",
    "aqui",
    "hoje",
    "ontem",
    "agora",
    "policia",
    "civil",
    "militar",
    "federal",
    "homem",
    "mulher",
    "jovem",
    "suspeito",
    "preso",
    "presa",
    "presos",
    "bairros",
    "bairro",
    "cidade",
    "regiao",
    "acidente",
    "crime",
    "operacao",
    "noticia",
    "noticias",
    "brasil",
    "estado",
}


def _excerpt(text: str, max_len: int = 280) -> str:
    """Primeiras frases da matéria (resumo curto para o popup, com o link para a fonte)."""
    t = re.sub(r"\s+", " ", text or "").strip()
    if len(t) <= max_len:
        return t
    cut = t[:max_len]
    dot = cut.rfind(". ")
    return (cut[: dot + 1] if dot >= 120 else cut.rsplit(" ", 1)[0] + "…").strip()


class EventVenueMemory:
    """Lembra o local de eventos já resolvidos por cidade ("festival pe vermelho" -> Parque de Exposições...),
    para que outras matérias do MESMO evento herdem o local. Pré-carrega do banco os eventos recentes."""

    def __init__(self, sb: SupabaseClient | None = None, days: int = 45) -> None:
        self.sb = sb
        self.days = days
        self._by_city: dict[str, dict[str, str]] = {}

    def _ensure(self, city: dict[str, Any]) -> dict[str, str]:
        slug = city["slug"]
        if slug in self._by_city:
            return self._by_city[slug]
        mem: dict[str, str] = {}
        self._by_city[slug] = mem
        if self.sb is not None:
            since = (datetime.now(timezone.utc) - timedelta(days=self.days)).strftime("%Y-%m-%d")
            try:
                rows = (
                    self.sb.get(
                        "/rest/v1/occurrences?select=titulo,local_nome&escopo=eq.evento&local_nome=not.is.null"
                        f"&city_slug=eq.{urllib.parse.quote(slug)}&data_local=gte.{since}&limit=500"
                    )
                    or []
                )
            except Exception:
                rows = []
            for r in rows:
                self.remember(city, r.get("titulo") or "", r.get("local_nome") or "")
        return mem

    def remember(self, city: dict[str, Any], titulo: str, venue: str) -> None:
        if not venue:
            return
        mem = self._by_city.setdefault(city["slug"], {})
        for key in event_name_keys(titulo, city.get("nome", "")):
            mem.setdefault(key, venue)

    def recall(self, city: dict[str, Any], titulo: str) -> str:
        mem = self._ensure(city)
        for key in sorted(event_name_keys(titulo, city.get("nome", "")), key=len, reverse=True):
            if key in mem:
                return mem[key]
        return ""


def enrich_event_venue(
    raw_it: dict[str, Any],
    cls: dict[str, Any],
    city: dict[str, Any],
    resolver: PublisherArticleResolver,
    candidate_bases: list[str] | None = None,
    memory: EventVenueMemory | None = None,
) -> tuple[str, str]:
    """(local, trecho) de um evento, do mais barato ao mais caro:
    1) título + resumo; 2) memória de eventos da cidade (mesmo evento já resolvido em outra matéria);
    3) texto completo da matéria no feed do portal.
    Determinístico (sem LLM): o texto da matéria nunca é enviado a um modelo."""
    city_nome = city.get("nome", "")
    titulo = cls.get("titulo") or raw_it.get("titulo") or ""
    if is_roundup_title(titulo) or is_roundup_title(raw_it.get("titulo") or ""):
        return "", ""
    head = f"{cls.get('titulo', '')}. {raw_it.get('titulo', '')}. {cls.get('resumo', '')} {raw_it.get('resumo', '')}"
    venue = extract_venue(head, city_nome)
    if not venue and memory is not None:
        venue = memory.recall(city, titulo)
    article = ""
    if not venue:
        article = resolver.article_text(raw_it, candidate_bases)
        venue = extract_venue(article, city_nome) if article else ""
    if venue and memory is not None:
        memory.remember(city, titulo, venue)
    return venue, _excerpt(article) if article else ""


def title_tokens(titulo: str) -> set[str]:
    words = normalize_text(titulo).split()
    return {w for w in words if len(w) >= 4 and w not in PT_STOPWORDS}


def find_similar_occurrence_id(
    cluster_index: dict[tuple[str, str, str, str], list[tuple[str, set[str]]]],
    city_slug: str | None,
    escopo: str,
    tipo: str,
    data_local: str,
    titulo: str,
) -> str | None:
    key = (city_slug or "nacional", escopo, tipo, data_local)
    candidates = cluster_index.get(key)
    if not candidates:
        return None
    toks = title_tokens(titulo)
    if len(toks) < 3:
        return None
    for occ_id, existing_toks in candidates:
        if len(existing_toks) < 3:
            continue
        inter = len(toks & existing_toks)
        union = len(toks | existing_toks)
        if union > 0 and (inter / union) >= 0.50:
            return occ_id
    return None


def load_recent_dedup_state(
    sb: SupabaseClient, city_slugs: list[str], days: int = 14, escopo: str = ""
) -> tuple[set[str], dict[str, str], dict[tuple[str, str, str, str], list[tuple[str, set[str]]]]]:
    now_utc = datetime.now(timezone.utc)
    since_iso = (now_utc - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")
    src_since_iso = (now_utc - timedelta(days=min(days, 7))).strftime("%Y-%m-%dT%H:%M:%SZ")
    links: set[str] = set()
    fp_to_id: dict[str, str] = {}
    cluster_index: dict[tuple[str, str, str, str], list[tuple[str, set[str]]]] = {}

    def ingest_rows(rows: list[dict[str, Any]]) -> None:
        for r in rows:
            occ_id = str(r.get("id") or "").strip()
            if r.get("link_principal"):
                links.add(r["link_principal"].strip())
            if occ_id and r.get("dedup_fingerprint"):
                fp_to_id[r["dedup_fingerprint"].strip()] = occ_id
            if occ_id and r.get("titulo") and r.get("data_local"):
                key = (
                    r.get("city_slug") or "nacional",
                    str(r.get("escopo") or "crime"),
                    str(r.get("tipo") or "outro"),
                    str(r.get("data_local")),
                )
                cluster_index.setdefault(key, []).append((occ_id, title_tokens(r["titulo"])))

    # Filtra escopo no banco: evita baixar ~20 mil vagas de emprego durante coletas horárias de crimes/trânsito/clima/serviços
    escopo_filter = (
        f"&escopo=eq.{urllib.parse.quote(escopo)}"
        if escopo in ("crime", "transito", "evento", "servicos", "clima", "emprego")
        else "&escopo=neq.emprego"
    )

    if city_slugs:
        for i in range(0, len(city_slugs), 15):
            chunk = ",".join(city_slugs[i : i + 15])
            rows = sb.get_all(
                f"/rest/v1/occurrences?select=id,city_slug,escopo,tipo,data_local,titulo,link_principal,dedup_fingerprint"
                f"&city_slug=in.({urllib.parse.quote(chunk, safe=',')})"
                f"{escopo_filter}"
                f"&data_hora_utc=gte.{urllib.parse.quote(since_iso)}",
                order="data_hora_utc.desc,id.asc",
            )
            ingest_rows(rows)
    else:
        # Fatia em janelas de 3 dias ordenadas por data_hora_utc: evita offset>=1000 e scan dos milhares de
        # alertas INMET (esfera='federal', escopo='clima') que causavam statement_timeout (57014) no PF.
        chunk_days = 3
        for start_d in range(0, max(1, days), chunk_days):
            end_d = min(start_d + chunk_days, max(1, days))
            lo_iso = (now_utc - timedelta(days=end_d)).strftime("%Y-%m-%dT%H:%M:%SZ")
            hi_filter = (
                f"&data_hora_utc=lt.{urllib.parse.quote((now_utc - timedelta(days=start_d)).strftime('%Y-%m-%dT%H:%M:%SZ'))}"
                if start_d > 0
                else ""
            )
            rows = sb.get_all(
                f"/rest/v1/occurrences?select=id,city_slug,escopo,tipo,data_local,titulo,link_principal,dedup_fingerprint"
                f"&esfera=eq.federal&escopo=eq.crime&data_hora_utc=gte.{urllib.parse.quote(lo_iso)}{hi_filter}",
                order="data_hora_utc.desc,id.asc",
            )
            ingest_rows(rows)

    # Também evita reprocessar links já anexados em occurrence_sources (janela curta 7d, cache intra-job 35 min
    # compartilhado entre crime/transito/clima/servicos da mesma fatia para evitar 4x o mesmo download)
    try:
        src_cache = JOB_CACHE_DIR / f"occ_sources_{min(days, 7)}d_v1.json.gz"
        cached_links = read_json_gz_cache(src_cache, 35 * 60)
        if isinstance(cached_links, list):
            for lnk in cached_links:
                if lnk:
                    links.add(str(lnk).strip())
        else:
            src_rows = sb.get_all(
                f"/rest/v1/occurrence_sources?select=id,link&created_at=gte.{urllib.parse.quote(src_since_iso)}",
                order="created_at.desc,id.asc",
            )
            fetched_links = [str(sr["link"]).strip() for sr in src_rows if sr.get("link")]
            links.update(fetched_links)
            write_json_gz_cache(src_cache, fetched_links)
    except Exception:
        pass

    return links, fp_to_id, cluster_index


def _source_update_is_important(src: dict[str, Any], payload: dict[str, Any], now_dt: datetime) -> bool:
    """Usado no fallback (quando batch_update_sources ainda não existe no banco): evita PATCH redundante
    quando a fonte só confirmou 200/304 sem mudar etag/last_modified nem status de erro nas últimas 6h."""
    if payload.get("ultimo_erro") is not None or int(payload.get("falhas_consecutivas") or 0) > 0:
        return True
    if int(src.get("falhas_consecutivas") or 0) > 0 or src.get("ultimo_erro"):
        return True  # recuperação de falha
    if "etag" in payload and payload.get("etag") != src.get("etag"):
        return True
    if "last_modified" in payload and payload.get("last_modified") != src.get("last_modified"):
        return True
    prev_ok = str(src.get("ultimo_sucesso_em") or "").strip()
    if not prev_ok:
        return True
    try:
        prev_dt = datetime.fromisoformat(prev_ok.replace("Z", "+00:00"))
        return (now_dt - prev_dt) >= timedelta(hours=6)
    except Exception:
        return True


def flush_source_updates(sb: SupabaseClient, updates: list[tuple[dict[str, Any], dict[str, Any]]]) -> int:
    """Grava atualizações de status/ETag das fontes em lote (1 RPC em vez de centenas de PATCHs individuais).
    Se a RPC `batch_update_sources` ainda não estiver aplicada no banco, cai para PATCH apenas nas mudanças relevantes."""
    if not updates:
        return 0
    rows = [{"id": src["id"], **payload} for src, payload in updates]
    try:
        for i in range(0, len(rows), 200):
            sb.rpc("batch_update_sources", {"p_rows": rows[i : i + 200]})
        return len(rows)
    except RuntimeError as exc:
        if "batch_update_sources" not in str(exc) and "PGRST202" not in str(exc):
            raise
    now_dt = datetime.now(timezone.utc)
    patched = 0
    for src, payload in updates:
        if not _source_update_is_important(src, payload, now_dt):
            continue
        try:
            sb.patch(f"/rest/v1/sources?id=eq.{src['id']}", payload)
            patched += 1
        except Exception:
            pass
    return patched


def should_auto_pause(src: dict[str, Any], avaliados: int, relevantes: int, min_items: int, min_rate: float) -> bool:
    """Feed direto com aproveitamento baixo na LLM nos últimos dias (veículo nacional, portal que replica
    política e notícias de outras cidades). Busca do Google News nunca: ela já filtra pela cidade, e pausar
    tiraria a cobertura da cidade inteira. config_json.fixa = true protege uma fonte da pausa."""
    if min_items <= 0 or src.get("tipo_coleta") == "gnews_rss" or (src.get("config_json") or {}).get("fixa"):
        return False
    return avaliados >= min_items and relevantes < min_rate * avaliados


def record_source_scores(
    sb: SupabaseClient,
    scores: dict[Any, list[int]],
    sources_by_id: dict[Any, dict[str, Any]],
    min_items: int,
    min_rate: float,
    days: int = 7,
) -> list[str]:
    """Soma o placar desta execução (fonte -> [avaliados, relevantes]) e pausa as fontes que ficaram abaixo do
    mínimo. Devolve os nomes das pausadas. Sem a tabela/RPC no banco (schema.sql não reaplicado), não faz nada."""
    rows = [{"source_id": sid, "avaliados": a, "relevantes": r} for sid, (a, r) in scores.items() if a > 0]
    if not rows:
        return []
    try:
        totals = sb.rpc("bump_source_stats", {"p_rows": rows, "p_days": days}) or []
    except RuntimeError as exc:
        if "bump_source_stats" in str(exc) or "PGRST202" in str(exc):
            print("  Placar de fontes indisponível (aplique o supabase/schema.sql): seguindo sem ele.")
            return []
        raise
    paused: list[str] = []
    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    for t in totals:
        src = sources_by_id.get(t.get("source_id"))
        if not src or not should_auto_pause(
            src, int(t.get("avaliados") or 0), int(t.get("relevantes") or 0), min_items, min_rate
        ):
            continue
        cfg = dict(src.get("config_json") or {})
        cfg["pausa_auto"] = {"em": now_iso, "dias": days, "avaliados": t["avaliados"], "relevantes": t["relevantes"]}
        sb.patch(f"/rest/v1/sources?id=eq.{src['id']}", {"ativa": False, "config_json": cfg, "updated_at": now_iso})
        paused.append(f"{src['nome']} ({t['relevantes']}/{t['avaliados']})")
    return paused


def main() -> int:
    started_at = time.time()
    parser = argparse.ArgumentParser(description="RadarBR — Worker de coleta automática horária.")
    parser.add_argument(
        "--regiao", default="all", choices=["all", "norte", "nordeste", "centro-oeste", "sudeste", "sul"]
    )
    parser.add_argument(
        "--fatia",
        default="",
        metavar="K/N",
        help="Fatia K de N (1..N) das cidades com fonte, em ordem de prioridade e distribuídas em rodízio "
        "(cada fatia recebe grandes e menores: jobs paralelos com tempo parecido).",
    )
    parser.add_argument("--cidade", default="", help="Slug específico de uma cidade (ex.: campo-grande-ms).")
    parser.add_argument(
        "--escopo", default="all", choices=["all", "crime", "transito", "evento", "servicos", "clima", "pf"]
    )
    parser.add_argument("--max-per-source", type=int, default=12, help="Máximo de itens lidos por feed.")
    parser.add_argument("--max-llm", type=int, default=120, help="Máximo de itens enviados ao LLM por execução.")
    parser.add_argument(
        "--batch-size",
        type=int,
        default=15,
        help="Tamanho do lote por chamada LLM (lotes maiores diluem o prompt de sistema fixo).",
    )
    parser.add_argument("--worker-name", default="local-ingest", help="Nome do worker salvo em ingestion_runs.")
    parser.add_argument("--no-llm", action="store_true", help="Usa apenas classificador heurístico local.")
    parser.add_argument("--no-osm", action="store_true", help="Desliga consultas ao Nominatim/OSM.")
    parser.add_argument(
        "--funil-regras",
        action="store_true",
        help="Liga o classificador por nota antes da LLM (desligado até a calibração contra a LLM terminar).",
    )
    parser.add_argument(
        "--sem-motor-local",
        action="store_true",
        help="Desliga o motor local de rua/bairro (comparação antes/depois).",
    )
    parser.add_argument(
        "--prazo-llm",
        type=float,
        default=0,
        help="Minutos (desde o início) em que a LLM pode ser usada; depois, os lotes vão para a heurística (0 = sem prazo).",
    )
    parser.add_argument(
        "--pausa-min-itens",
        type=int,
        default=20,
        help="Feed direto com pelo menos N matérias avaliadas pela LLM em 7 dias pode ser pausado (0 = nunca pausa).",
    )
    parser.add_argument(
        "--pausa-min-relevancia",
        type=float,
        default=0.15,
        help="Aproveitamento mínimo (relevantes/avaliadas) em 7 dias para o feed direto seguir ativo.",
    )
    parser.add_argument("--ignore-etag", action="store_true", help="Ignora etag/last_modified salvos nas fontes.")
    parser.add_argument(
        "--max-age-days",
        type=int,
        default=None,
        help="Descarta itens publicados há mais de N dias (padrão: 7 para servicos/clima, sem limite nos demais).",
    )
    parser.add_argument("--dry-run", action="store_true", help="Executa coleta/classificação sem gravar no Supabase.")
    args = parser.parse_args()

    dev_vars = load_local_dev_vars()
    sb_url = get_env("SUPABASE_URL", dev_vars)
    sb_key = get_env("SUPABASE_SERVICE_ROLE_KEY", dev_vars)
    groq_key = "" if args.no_llm else get_env("GROQ_API_KEY", dev_vars)
    gemini_key = "" if args.no_llm else get_env("GEMINI_API_KEY", dev_vars)
    google_key = get_env("GOOGLE_MAPS_API_KEY", dev_vars)
    google_cap = int(get_env("GOOGLE_GEO_MONTHLY_LIMIT", dev_vars, "3500"))

    if not sb_url or not sb_key:
        print("Erro: defina SUPABASE_URL e SUPABASE_SERVICE_ROLE_KEY.", file=sys.stderr)
        return 1

    sb = SupabaseClient(sb_url, sb_key)

    # 1. Carrega cidades ativas (cache local 24h comprimido: evita baixar 5.570 cidades 16x/hora no Actions)
    all_cities = load_cached_cities(sb)
    all_cities = sort_cities_by_priority(all_cities)
    cities_by_slug = {c["slug"]: c for c in all_cities}
    city_index = build_city_token_index(all_cities)
    city_rank = {c["slug"]: idx for idx, c in enumerate(all_cities)}

    if args.cidade:
        target_slugs = [args.cidade.strip().lower()] if args.cidade.strip().lower() in cities_by_slug else []
        if not target_slugs:
            print(f"Erro: cidade '{args.cidade}' não encontrada ou inativa em public.cities.", file=sys.stderr)
            return 1
    elif args.escopo == "pf":
        target_slugs = []
    elif args.fatia:
        k, n = (int(x) for x in args.fatia.split("/", 1))
        sourced = load_cached_sourced_city_slugs(sb)
        ordered = [c["slug"] for c in all_cities if c["slug"] in sourced]  # all_cities já está em ordem de prioridade
        target_slugs = ordered[k - 1 :: n]
    elif args.regiao != "all":
        target_slugs = [c["slug"] for c in all_cities if c["regiao"] == args.regiao]
    else:
        target_slugs = list(cities_by_slug.keys())

    # 2. Carrega fontes ativas (cache intra-job 35 min: crime/transito/clima/servicos da mesma fatia leem 1x)
    if args.escopo == "pf":
        raw_sources = sb.get("/rest/v1/sources?select=*&ativa=eq.true&city_slug=is.null&limit=200") or []
    elif target_slugs:
        slug_sig = f"{len(target_slugs)}_{zlib.crc32(','.join(sorted(target_slugs)).encode('utf-8')) & 0xFFFFFFFF:08x}"
        src_slice_cache = JOB_CACHE_DIR / f"sources_slice_{slug_sig}_v1.json.gz"
        cached_srcs = None if args.cidade else read_json_gz_cache(src_slice_cache, 35 * 60)
        if isinstance(cached_srcs, list):
            raw_sources = cached_srcs
        else:
            raw_sources = []
            for i in range(0, len(target_slugs), 60):
                slug_csv = ",".join(target_slugs[i : i + 60])
                chunk_rows = sb.get_all(
                    f"/rest/v1/sources?select=*&ativa=eq.true&city_slug=in.({urllib.parse.quote(slug_csv, safe=',')})",
                    order="id",
                )
                raw_sources.extend(chunk_rows)
            if not args.cidade and raw_sources:
                write_json_gz_cache(src_slice_cache, raw_sources)
    else:
        raw_sources = []

    sources = [
        s for s in raw_sources if source_matches_scope(s, args.escopo) and int(s.get("falhas_consecutivas") or 0) < 12
    ]
    # Rodízio só na coleta horária: eventos rodam 2x/dia (sempre nas mesmas horas) e coleta manual de uma
    # cidade deve trazer tudo
    if not args.cidade and args.escopo not in ("evento", "pf", "all"):
        hour_utc = datetime.now(timezone.utc).hour
        skipped = len(sources)
        sources = [s for s in sources if source_in_rotation(s, hour_utc)]
        skipped -= len(sources)
        if skipped:
            print(f"Rodízio: {skipped} fontes de cidades populosas ficam para as próximas horas.")
    # Atualiza fontes respeitando ordem: Capitais mais populosas -> Cidades mais populosas -> PF/Nacional
    sources.sort(key=lambda s: (city_rank.get(s.get("city_slug") or "", 999999), int(s.get("id") or 0)))

    if not sources:
        print(
            f"Nenhuma fonte ativa encontrada para regiao={args.regiao}, cidade={args.cidade or '-'}, escopo={args.escopo}."
        )
        return 0

    # 3. Abre telemetria em ingestion_runs
    run_id = None
    run_escopo = "mixed" if args.escopo == "all" else args.escopo
    if not args.dry_run:
        created = sb.post(
            "/rest/v1/ingestion_runs",
            {
                "worker_name": args.worker_name,
                "regiao": args.cidade or (f"fatia-{args.fatia}" if args.fatia else args.regiao),
                "escopo": run_escopo,
                "status": "running",
            },
        )
        if isinstance(created, list) and created:
            run_id = created[0].get("run_id")

    dedup_days = 35 if args.escopo == "evento" else 14
    try:
        seen_links, fp_to_id, cluster_index = load_recent_dedup_state(
            sb, target_slugs, days=dedup_days, escopo=args.escopo
        )
    except Exception as exc:
        if run_id:
            try:
                patch_run_telemetry(
                    sb,
                    run_id,
                    {
                        "status": "error",
                        "finished_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                        "erros_json": [f"dedup_state: {str(exc)[:260]}"],
                    },
                )
            except Exception:
                pass
        raise
    classifier = LLMClassifier(
        groq_key=groq_key,
        gemini_key=gemini_key,
        cf_account_id="" if args.no_llm else get_env("CLOUDFLARE_ACCOUNT_ID", dev_vars),
        cf_api_token="" if args.no_llm else get_env("CLOUDFLARE_API_TOKEN", dev_vars),
    )
    # Orçamento diário de tokens: fatia justa desta execução (camada x região x hora), limitada ao que resta em 24 h
    if args.cidade or args.escopo not in SCOPE_TOKEN_SHARE:
        run_kind, parts = "manual", 1
    else:
        if args.fatia:
            parts = int(args.fatia.split("/", 1)[1])
        else:
            parts = REGIONS_IN_PARALLEL if args.regiao != "all" else 1
        run_kind = args.escopo
    budget = None if args.no_llm else load_run_budget(None if args.dry_run else sb, run_kind, parts, dev_vars)
    classifier.apply_budget(budget)
    if args.prazo_llm > 0:
        classifier.deadline = started_at + args.prazo_llm * 60
    if budget:
        print(budget.describe())
    geocoder = LayeredGeocoder(
        sb=sb,
        google_api_key=google_key,
        google_monthly_cap=google_cap,
        enable_osm=not args.no_osm,
        dry_run=args.dry_run,
    )
    article_resolver = PublisherArticleResolver(max_feeds=15, timeout=8)
    venue_memory = EventVenueMemory(None if args.dry_run else sb)

    stats = {
        "itens_lidos": 0,
        "itens_llm": 0,
        "novos": 0,
        "duplicados": 0,
        "fontes_agrupadas": 0,
        "descartados": 0,
        "locais_extraidos": 0,
        "bairros_afetados": 0,
        "sem_ia_orcamento": 0,
        "sem_ia_prazo": 0,
        "fora_da_cidade": 0,
        "ruas_motor_local": 0,
        "itens_regra": 0,
        "precisao": {},
        "erros": [],
    }
    new_occurrences: dict[str, dict[str, Any]] = {}
    new_occ_sources: list[dict[str, Any]] = []
    # Atualizações de status/ETag das fontes acumuladas para envio em lote (1 RPC no fim)
    source_updates: list[tuple[dict[str, Any], dict[str, Any]]] = []
    # Placar por fonte: [avaliadas pela LLM, relevantes] (heurística e regra não contam)
    source_scores: dict[Any, list[int]] = {}

    print(
        f"Iniciando coleta | worker={args.worker_name} | escopo={args.escopo} | "
        f"regiao={args.cidade or ('fatia-' + args.fatia if args.fatia else args.regiao)} | fontes={len(sources)} | "
        f"llm={'ativo' if classifier.enabled else 'heuristica'} | dry_run={args.dry_run}"
    )

    max_age_days = args.max_age_days if args.max_age_days is not None else default_max_age_days(args.escopo)
    max_age_cutoff = (
        (datetime.now(timezone.utc) - timedelta(days=max_age_days)).strftime("%Y-%m-%dT%H:%M:%SZ")
        if max_age_days > 0
        else ""
    )

    # Feeds diretos (sites diferentes) são baixados em paralelo antes; o Google News segue em sequência,
    # espaçado, dentro do laço
    prefetched = prefetch_direct_feeds(sources, args)

    gnews_blocked_streak = 0
    gnews_skipped = 0
    for src in sources:
        src_id = src["id"]
        src_url = src["url"]
        src_name = src["nome"]
        # Google News bloqueou este IP: o resto fica para a próxima hora (não gasta o tempo do job)
        if gnews_blocked_streak >= 5 and "news.google.com" in src_url:
            gnews_skipped += 1
            if gnews_skipped == 1:
                stats["erros"].append(
                    "google_news: 5 bloqueios (429) seguidos; buscas restantes adiadas para a proxima hora"
                )
            continue
        city_slug = src.get("city_slug")
        city = cities_by_slug.get(city_slug) if city_slug else None
        tz_name = city["timezone"] if city else "America/Sao_Paulo"
        cfg = src.get("config_json") or {}
        source_target = str(cfg.get("target_escopo") or "crime")
        target_escopo = effective_escopo_for_source(source_target, args.escopo)
        use_cache_headers = not args.ignore_etag and not shares_feed_cache(source_target, args.escopo)
        default_esfera = str(cfg.get("esfera") or ("federal" if city is None else "municipal"))
        default_origem = str(cfg.get("origem") or "midia")
        filter_city = str(cfg.get("filter_city") or "").strip()
        check_city_mention = needs_city_mention(src)
        catalog_feed = bool(cfg.get("cidades"))  # feed direto do catálogo de jornais locais (Guia de Mídia)

        try:
            if src_id in prefetched:
                ok, result = prefetched[src_id]
                if not ok:
                    raise result
                status_code, xml_bytes, new_etag, new_lm = result
            else:
                status_code, xml_bytes, new_etag, new_lm = fetch_feed(
                    src_url,
                    etag=src.get("etag") if use_cache_headers else None,
                    last_modified=src.get("last_modified") if use_cache_headers else None,
                )
            now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            if not args.dry_run:
                cache_fields = {"etag": new_etag, "last_modified": new_lm} if use_cache_headers else {}
                source_updates.append(
                    (
                        src,
                        {
                            **cache_fields,
                            "ultimo_sucesso_em": now_iso,
                            "ultimo_erro": None,
                            "falhas_consecutivas": 0,
                            "updated_at": now_iso,
                        },
                    )
                )
            if status_code == 304:
                continue

            items = parse_rss_or_atom(xml_bytes, src_name, tz_name, limit=args.max_per_source)
            stats["itens_lidos"] += len(items)
            if "news.google.com" in src_url:
                gnews_blocked_streak = 0
        except Exception as exc:
            err_msg = f"{src_name}: {str(exc)[:180]}"
            stats["erros"].append(err_msg)
            rate_limited = is_rate_limited(exc)
            if rate_limited and "news.google.com" in src_url:
                gnews_blocked_streak += 1
            if not args.dry_run:
                # Bloqueio por excesso de requisições não é defeito da fonte: não conta para desativá-la
                fails = int(src.get("falhas_consecutivas") or 0) + (0 if rate_limited else 1)
                source_updates.append(
                    (
                        src,
                        {
                            "ultimo_erro": str(exc)[:300],
                            "falhas_consecutivas": fails,
                            "updated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                        },
                    )
                )
            continue

        # Pré-filtro + deduplicação por link
        candidates: list[dict[str, Any]] = []
        for it in items:
            if it["link"] in seen_links:
                stats["duplicados"] += 1
                continue
            if max_age_cutoff and str(it.get("data_hora_utc") or "") < max_age_cutoff:
                stats["descartados"] += 1
                continue
            if filter_city:
                txt_norm = normalize_text(f"{it['titulo']} {it['resumo']}")
                if normalize_text(filter_city) not in txt_norm:
                    stats["descartados"] += 1
                    continue
            if not passes_prefilter(it["titulo"], it.get("resumo", ""), target_escopo):
                stats["descartados"] += 1
                continue
            # Busca aberta por cidade no Google News: só fica se o texto citar a cidade ou um bairro dela
            # (e se o título não atribuir o fato a outro município)
            if city is not None and check_city_mention:
                home_nbs = geocoder.neighborhood_names(city["slug"])
                title_clean = strip_rss_boilerplate(it["titulo"])
                if not text_mentions_city_name(title_clean, city) and other_city_cited(
                    title_clean, title_clean, city, cities_by_slug.values(), home_nbs, city_index
                ):
                    stats["descartados"] += 1
                    stats["fora_da_cidade"] += 1
                    continue
                if not text_mentions_city(f"{title_clean} {it.get('resumo', '')}", city, home_nbs):
                    stats["descartados"] += 1
                    stats["fora_da_cidade"] += 1
                    continue
            elif catalog_feed or city is not None:
                # Feeds diretos locais, RSS curados e portais via Google News (domains): ficam na cidade
                # do veículo, mas descartam matérias cujo título ou resumo limpo cite outro município
                item_city = resolve_direct_feed_city(
                    src,
                    city,
                    it["titulo"],
                    cities_by_slug,
                    geocoder.neighborhood_names,
                    summary=it.get("resumo", ""),
                    city_index=city_index,
                )
                if item_city is None:
                    stats["descartados"] += 1
                    stats["fora_da_cidade"] += 1
                    continue
                it["_city"] = item_city
            candidates.append(it)

        if not candidates:
            continue

        city_label = f"{city['nome']} - {city['uf']}" if city else "Brasil (Nacional PF/PRF)"

        # Funil de categorias: o que o classificador por nota decide com confiança não vai para a LLM
        decided: list[tuple[dict[str, Any], dict[str, Any]]] = []
        to_llm = candidates
        if args.funil_regras:
            to_llm = []
            for it in candidates:
                cls_rule = decisive_classify_item(it, target_escopo, default_esfera)
                if cls_rule:
                    decided.append((it, cls_rule))
                else:
                    to_llm.append(it)
            stats["itens_regra"] += len(decided)

        def classified_batches(
            decided: list[tuple[dict[str, Any], dict[str, Any]]] = decided,
            to_llm: list[dict[str, Any]] = to_llm,
            city_label: str = city_label,
            target_escopo: str = target_escopo,
            default_esfera: str = default_esfera,
            src_id: Any = src_id,
        ):
            if decided:
                yield decided
            # Classificação em lotes (só o que a regra não decidiu)
            for i in range(0, len(to_llm), args.batch_size):
                batch = to_llm[i : i + args.batch_size]
                allow_llm = classifier.enabled and stats["itens_llm"] < args.max_llm and not classifier.past_deadline()
                if allow_llm:
                    classified, used_llm = classifier.classify_batch(batch, city_label, target_escopo, default_esfera)
                    if used_llm:
                        stats["itens_llm"] += len(batch)
                        score = source_scores.setdefault(src_id, [0, 0])
                        score[0] += len(batch)
                        score[1] += sum(1 for c in classified if c.get("relevant", True))
                else:
                    from radarbr_lib import heuristic_classify_item

                    if classifier.past_deadline():
                        stats["sem_ia_prazo"] += len(batch)  # prazo da execução vencido: o job não pode estourar
                    elif classifier.budget_limited:
                        stats["sem_ia_orcamento"] += len(
                            batch
                        )  # fatia do dia esgotada: heurística (visível na telemetria)
                    classified = [heuristic_classify_item(it, target_escopo, default_esfera) for it in batch]
                yield list(zip(batch, classified, strict=True))  # classify_batch devolve um resultado por item

        for pairs in classified_batches():
            for raw_it, cls in pairs:
                if not cls.get("relevant", True):
                    stats["descartados"] += 1
                    continue

                # Feed regional do catálogo: cidade resolvida no pré-filtro. Fontes nacionais (PF/PRF):
                # tenta vincular a uma cidade citada
                resolved_city = raw_it.get("_city") or city
                if resolved_city is None:
                    hint_text = f"{cls.get('cidade_mencionada', '')} {cls['titulo']} {cls.get('resumo', '')}"
                    resolved_city = match_city_from_text(hint_text, cities_by_slug)

                resolved_slug = resolved_city["slug"] if resolved_city else None
                occ_escopo = cls["escopo"]

                # Se a execução pediu escopo específico (crime/transito/evento/servicos/clima), respeita
                if args.escopo in ("crime", "transito", "evento", "servicos", "clima") and occ_escopo != args.escopo:
                    stats["descartados"] += 1
                    continue

                fp = build_dedup_fingerprint(
                    resolved_slug,
                    occ_escopo,
                    cls["data_local"],
                    cls["tipo"],
                    cls.get("bairro", ""),
                    cls["titulo"],
                )
                matched_occ_id = fp_to_id.get(fp) or find_similar_occurrence_id(
                    cluster_index,
                    resolved_slug,
                    occ_escopo,
                    cls["tipo"],
                    cls["data_local"],
                    cls["titulo"],
                )
                if matched_occ_id:
                    stats["duplicados"] += 1
                    stats["fontes_agrupadas"] += 1
                    new_occ_sources.append(
                        {
                            "occurrence_id": matched_occ_id,
                            "fonte": raw_it["fonte"][:140],
                            "link": raw_it["link"][:600],
                            "origem": default_origem,
                            "publicado_em": raw_it["data_hora_utc"],
                            "titulo": raw_it["titulo"][:280],
                        }
                    )
                    seen_links.add(raw_it["link"])
                    continue

                occ_id = build_occurrence_id(
                    resolved_slug, occ_escopo, raw_it["link"], cls["titulo"], cls["data_local"]
                )
                # Evento sem local: tenta título/resumo e, se preciso, a matéria completa no feed do portal
                if (
                    occ_escopo == "evento"
                    and resolved_city
                    and not (cls.get("local_nome") or cls.get("endereco"))
                    and not classifier.past_deadline()
                ):
                    venue, excerpt = enrich_event_venue(
                        raw_it,
                        cls,
                        resolved_city,
                        article_resolver,
                        candidate_bases=[f"https://{d}" for d in (cfg.get("domains") or [])],
                        memory=venue_memory,
                    )
                    if venue:
                        cls["local_nome"] = venue
                        stats["locais_extraidos"] += 1
                    if excerpt and not (cls.get("resumo") or raw_it.get("resumo")):
                        cls["resumo"] = excerpt
                afetados: list[str] = []
                if occ_escopo == "servicos" and resolved_city and cls.get("tipo") in AFFECTED_AREA_TIPOS:
                    body = raw_it.get("texto") or article_resolver.article_text(
                        raw_it, candidate_bases=[f"https://{d}" for d in (cfg.get("domains") or [])]
                    )
                    afetados = extract_affected_neighbourhoods(
                        " ".join([cls["titulo"], raw_it.get("resumo", ""), body]),
                        geocoder.neighborhood_entries(resolved_slug),
                        city_name=resolved_city["nome"],
                    )
                    if afetados and not cls.get("bairro"):
                        cls["bairro"] = afetados[0]
                    if len(afetados) < 2:
                        afetados = []  # um bairro só: fica no campo bairro
                    else:
                        stats["bairros_afetados"] += 1
                # Motor local: rua/rodovia por regra no título -> resumo -> corpo quando a LLM não trouxe endereço
                endereco = cls.get("endereco", "")
                if not endereco and not cls.get("local_nome") and not args.sem_motor_local:
                    endereco = extract_address(raw_it["titulo"], raw_it.get("resumo", ""), raw_it.get("texto", ""))
                    if endereco:
                        stats["ruas_motor_local"] += 1
                geo = geocoder.geocode(
                    city=resolved_city,
                    bairro=cls.get("bairro", ""),
                    endereco=endereco,
                    local_nome=cls.get("local_nome", ""),
                    titulo=cls["titulo"],
                    resumo=cls.get("resumo", ""),
                    seed_id=occ_id,
                    texto="" if args.sem_motor_local else raw_it.get("texto", ""),
                )
                stats["precisao"][geo["precisao"]] = stats["precisao"].get(geo["precisao"], 0) + 1

                row = {
                    "id": occ_id,
                    "city_slug": resolved_slug,
                    "escopo": occ_escopo,
                    "esfera": cls["esfera"],
                    "tipo": cls["tipo"],
                    "titulo": cls["titulo"][:280],
                    "resumo": (cls.get("resumo") or raw_it.get("resumo") or "")[:1000] or None,
                    "data_hora_utc": raw_it["data_hora_utc"],
                    "data_local": cls["data_local"],
                    "hora_local": cls["hora_local"],
                    "data_fim_local": cls.get("data_fim_local"),
                    "hora_fim_local": None,
                    "cidade_nome": resolved_city["nome"]
                    if resolved_city
                    else (cls.get("cidade_mencionada") or "Brasil"),
                    "uf": resolved_city["uf"] if resolved_city else None,
                    "local_nome": (cls.get("local_nome") or "")[:180] or None,
                    "bairro": (geo.get("bairro") or cls.get("bairro") or "")[:140],
                    "bairros_afetados": afetados,
                    "endereco": (endereco or "")[:260],
                    "lat": geo["lat"],
                    "lng": geo["lng"],
                    "precisao": geo["precisao"],
                    "geo_fonte": geo["geo_fonte"],
                    "origem": default_origem,
                    "gratuito": cls.get("gratuito"),
                    "gravidade": cls.get("gravidade"),
                    "fonte_principal": raw_it["fonte"][:140],
                    "link_principal": raw_it["link"][:600],
                    "dedup_fingerprint": fp,
                }

                new_occurrences[occ_id] = row
                seen_links.add(raw_it["link"])
                fp_to_id[fp] = occ_id
                ck = (resolved_slug or "nacional", occ_escopo, cls["tipo"], cls["data_local"])
                cluster_index.setdefault(ck, []).append((occ_id, title_tokens(cls["titulo"])))

    occ_rows = list(new_occurrences.values())
    stats["novos"] = len(occ_rows)

    if args.dry_run:
        print(
            f"[DRY-RUN] lidos={stats['itens_lidos']} | llm={stats['itens_llm']} | "
            f"novos={stats['novos']} | agrupados={stats['fontes_agrupadas']} | "
            f"duplicados={stats['duplicados']} | descartados={stats['descartados']} | fora_da_cidade={stats['fora_da_cidade']} | "
            f"itens_regra={stats['itens_regra']} | locais_extraidos={stats['locais_extraidos']} | bairros_afetados={stats['bairros_afetados']} | ruas_motor_local={stats['ruas_motor_local']} | "
            f"precisao={stats['precisao']} | erros={len(stats['erros'])}"
        )
        for sample in occ_rows[:8]:
            print(
                f"  + [{sample['escopo']}/{sample['tipo']}] ({sample['city_slug'] or 'BR'} | "
                f"{sample['precisao']}/{sample['geo_fonte']}) {sample['titulo'][:90]}"
            )
        if stats["erros"]:
            print("  Avisos de fontes:", "; ".join(stats["erros"][:5]))
        return 0

    # 4. Grava lotes no Supabase
    final_status = "ok"
    try:
        if occ_rows:
            try:
                sb.upsert("occurrences", "id", occ_rows)
            except RuntimeError as exc:
                # Banco ainda sem bairros_afetados (schema.sql não reaplicado): grava sem a lista
                if "bairros_afetados" not in str(exc):
                    raise
                sb.upsert(
                    "occurrences", "id", [{k: v for k, v in r.items() if k != "bairros_afetados"} for r in occ_rows]
                )
        if new_occ_sources:
            try:
                sb.upsert("occurrence_sources", "occurrence_id,link", new_occ_sources, ignore_duplicates=True)
            except RuntimeError as exc:
                # Banco ainda sem a coluna occurrence_sources.titulo (schema.sql não reaplicado): grava sem o título
                if "titulo" not in str(exc):
                    raise
                legacy = [{k: v for k, v in r.items() if k != "titulo"} for r in new_occ_sources]
                sb.upsert("occurrence_sources", "occurrence_id,link", legacy, ignore_duplicates=True)
        if stats["erros"]:
            final_status = "partial"
        try:
            flush_source_updates(sb, source_updates)
        except Exception as exc:  # falha de telemetria de fonte não derruba a coleta
            stats["erros"].append(f"atualização de fontes: {str(exc)[:160]}")
        try:
            paused = record_source_scores(
                sb, source_scores, {s["id"]: s for s in sources}, args.pausa_min_itens, args.pausa_min_relevancia
            )
        except Exception as exc:  # o placar nunca derruba a coleta
            paused = []
            stats["erros"].append(f"placar de fontes: {str(exc)[:160]}")
        stats["fontes_pausadas"] = paused
        if paused:
            print(f"  Fontes pausadas por baixo aproveitamento: {'; '.join(paused[:10])}")
    except Exception as exc:
        final_status = "error"
        stats["erros"].append(f"Upsert Supabase: {str(exc)[:220]}")
        raise
    finally:
        if run_id:
            try:
                patch_run_telemetry(
                    sb,
                    run_id,
                    {
                        "status": final_status,
                        "finished_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                        "itens_lidos": stats["itens_lidos"],
                        "itens_llm": stats["itens_llm"],
                        "novos": stats["novos"],
                        "duplicados": stats["duplicados"],
                        "tokens_groq": classifier.tokens_groq,
                        "tokens_gemini": classifier.tokens_gemini,
                        "google_geo_calls": geocoder.google_calls_used,
                        # Falhas de IA (modelo aposentado, cota, JSON inválido) e cortes por orçamento ficam visíveis
                        "erros_json": run_notes(stats, classifier),
                    },
                    workers_ai_tokens=classifier.tokens_workers_ai,
                )
            except Exception:
                pass

    print(
        f"Concluído [{final_status}] | lidos={stats['itens_lidos']} | llm={stats['itens_llm']} | "
        f"novos={stats['novos']} | duplicados={stats['duplicados']} | descartados={stats['descartados']} | "
        f"fora_da_cidade={stats['fora_da_cidade']} | itens_regra={stats['itens_regra']} | tokens_groq={classifier.tokens_groq} | tokens_workers_ai={classifier.tokens_workers_ai} | "
        f"tokens_gemini={classifier.tokens_gemini} | sem_ia_orcamento={stats['sem_ia_orcamento']} | "
        f"sem_ia_prazo={stats['sem_ia_prazo']} | "
        f"schema_violations={classifier.schema_violations} | injection_signals={classifier.injection_signals} | "
        f"google_geo={geocoder.google_calls_used} | erros={len(stats['erros'])}"
    )
    if classifier.errors:
        print("  Falhas de IA:", ", ".join(sorted(set(classifier.errors))[:12]))
    return 0


def run_notes(stats: dict[str, Any], classifier: LLMClassifier) -> list[str]:
    notes = stats["erros"][:20] + [f"llm {e}" for e in classifier.errors[:8]]
    if stats.get("itens_regra"):
        notes.append(f"funil: {stats['itens_regra']} itens classificados pela regra (sem LLM)")
    if stats.get("fora_da_cidade"):
        notes.append(f"fora_da_cidade: {stats['fora_da_cidade']} itens da busca sem citar a cidade (descartados)")
    if stats.get("sem_ia_orcamento"):
        notes.append(
            f"orcamento: {stats['sem_ia_orcamento']} itens classificados pela heuristica (fatia diaria esgotada)"
        )
    if stats.get("sem_ia_prazo"):
        notes.append(f"prazo: {stats['sem_ia_prazo']} itens classificados pela heuristica (prazo da LLM vencido)")
    if stats.get("fontes_pausadas"):
        notes.append(f"fontes_pausadas: {'; '.join(stats['fontes_pausadas'][:5])} (aproveitamento baixo em 7 dias)")
    return notes[:30]


def patch_run_telemetry(sb: SupabaseClient, run_id: str, payload: dict[str, Any], workers_ai_tokens: int = 0) -> None:
    """Grava a telemetria incluindo tokens do Workers AI; se o banco ainda não tem a coluna
    (schema.sql não reaplicado), grava o resto sem ela em vez de perder a telemetria inteira."""
    try:
        sb.patch(f"/rest/v1/ingestion_runs?run_id=eq.{run_id}", {**payload, "tokens_workers_ai": workers_ai_tokens})
    except RuntimeError as exc:
        if "tokens_workers_ai" not in str(exc):
            raise
        sb.patch(f"/rest/v1/ingestion_runs?run_id=eq.{run_id}", payload)


if __name__ == "__main__":
    raise SystemExit(main())
