#!/usr/bin/env python3
"""
RadarBR — Catálogo de feeds diretos de jornais locais (fonte: Guia de Mídia, guiademidia.com.br).

Para cada município monitorado (capitais + população >= --min-pop):
  1. Acha a página "Jornais de <cidade>" no Guia de Mídia (listas "Lista cidades de UF" de cada estado).
  2. Lê os veículos listados nos blocos de jornais da página (descarta prefeituras/câmaras .gov.br/.leg.br).
  3. Descobre o feed RSS/Atom de cada site (<link rel="alternate">, /feed/, /rss; G1 regional) e valida:
     pelo menos 3 itens e o mais recente com até --max-age-days dias.
Grava data/feeds_locais.json, que o seed de fontes transforma em fontes `rss` diretas (link real da matéria,
sem o embrulho e o limite de requisições do Google News).

Uso:
  python scripts/build_local_feeds_catalog.py --min-pop 100000
  python scripts/build_local_feeds_catalog.py --only-city londrina-pr
"""

from __future__ import annotations

import argparse
import html
import json
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Any

from radarbr_lib import ROOT_DIR, SupabaseClient, get_env, load_local_dev_vars, normalize_text

GUIA_BASE = "https://www.guiademidia.com.br/"
OUTPUT_FILE = ROOT_DIR / "data" / "feeds_locais.json"
USER_AGENT = "Mozilla/5.0 (compatible; RadarBR-catalog/1.0; +https://github.com/saiefert/radarbr)"
GUIA_INTERVAL = 1.0  # s entre páginas do Guia de Mídia
MAX_BYTES = 2_000_000

# Pasta do estado no Guia de Mídia -> UF
STATE_FOLDERS = {
    "acre": "AC",
    "alagoas": "AL",
    "amapa": "AP",
    "amazonas": "AM",
    "bahia": "BA",
    "ceara": "CE",
    "distrito-federal": "DF",
    "espirito-santo": "ES",
    "goias": "GO",
    "maranhao": "MA",
    "mato-grosso": "MT",
    "mato-grosso-do-sul": "MS",
    "minas-gerais": "MG",
    "para": "PA",
    "paraiba": "PB",
    "parana": "PR",
    "pernambuco": "PE",
    "piaui": "PI",
    "rio-de-janeiro": "RJ",
    "rio-grande-do-norte": "RN",
    "rio-grande-do-sul": "RS",
    "rondonia": "RO",
    "roraima": "RR",
    "santa-catarina": "SC",
    "sao-paulo": "SP",
    "sergipe": "SE",
    "tocantins": "TO",
}
EXCLUDED_HOST_SUFFIXES = (".gov.br", ".leg.br", ".jus.br", ".mp.br")
EXCLUDED_HOSTS = (
    "facebook.com",
    "instagram.com",
    "youtube.com",
    "youtu.be",
    "twitter.com",
    "x.com",
    "tiktok.com",
    "whatsapp.com",
    "ge.globo.com",
    "wikipedia.org",
    "google.com",
)

_guia_lock = threading.Lock()
_guia_last = 0.0


def http_get(url: str, timeout: int = 15) -> tuple[str, str]:
    """(texto, url final). Lê no máximo MAX_BYTES."""
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "*/*"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read(MAX_BYTES)
        charset = resp.headers.get_content_charset() or "utf-8"
        return raw.decode(charset, errors="replace"), resp.geturl()


def guia_get(url: str) -> str:
    global _guia_last
    with _guia_lock:
        wait = GUIA_INTERVAL - (time.monotonic() - _guia_last)
        if wait > 0:
            time.sleep(wait)
        _guia_last = time.monotonic()
    return http_get(url, timeout=30)[0]


def _anchor_pairs(fragment: str) -> list[tuple[str, str]]:
    out = []
    for href, inner in re.findall(r'<a[^>]+href="([^"]+)"[^>]*>(.*?)</a>', fragment, re.S):
        text = " ".join(html.unescape(re.sub(r"<[^>]+>", " ", inner)).split())
        out.append((href.strip(), text))
    return out


def _state_folder(url: str) -> str | None:
    path = urllib.parse.urlparse(url).path.strip("/").split("/")
    return path[0] if path and path[0] in STATE_FOLDERS else None


def _city_name_from_anchor(text: str) -> str:
    """ "Notícias de Barueri" / "Jornais de Barueri" / "Barueri" -> "Barueri"."""
    return re.sub(r"^(?:not[ií]cias|jornais)\s+d[aeo]s?\s+", "", text.strip(), flags=re.I).strip()


def _index_page_uf(url: str) -> str | None:
    """jornaisdopara.htm -> PA; jornais/saopaulo/*.htm -> SP."""
    path = urllib.parse.urlparse(url).path.strip("/")
    if path.startswith("jornais/saopaulo/"):
        return "SP"
    m = re.fullmatch(r"jornaisd[aeo]s?([a-z]+)\.htm", path)
    if not m:
        return None
    for folder, uf in STATE_FOLDERS.items():
        if folder.replace("-", "") == m.group(1):
            return uf
    return None


def outlets_from_index_table(body: str, uf: str) -> dict[tuple[str, str], list[dict[str, str]]]:
    """Páginas de estado listam jornais numa tabela: <td><a href=site>Nome</a></td><td>Cidade</td>."""
    out: dict[tuple[str, str], list[dict[str, str]]] = {}
    for row in re.findall(r"<tr[^>]*>(.*?)</tr>", body, re.S):
        cells = re.findall(r"<td[^>]*>(.*?)</td>", row, re.S)
        if len(cells) < 2:
            continue
        anchors = _anchor_pairs(cells[0])
        city = " ".join(html.unescape(re.sub(r"<[^>]+>", " ", cells[-1])).split())
        if not anchors or not city:
            continue
        href, name = anchors[0]
        if _is_news_outlet(href):
            out.setdefault((uf, normalize_text(city)), []).append({"nome": name or href, "site": href})
    return out


def discover_city_pages() -> tuple[dict[tuple[str, str], str], dict[tuple[str, str], list[dict[str, str]]]]:
    """({(UF, nome_normalizado): url da página da cidade}, {(UF, nome): jornais das tabelas dos estados})."""
    home = guia_get(GUIA_BASE)
    seeds = {urllib.parse.urljoin(GUIA_BASE, h) for h, _ in _anchor_pairs(home)}
    index_pages = sorted(u for u in seeds if _index_page_uf(u))
    # Uma página de cidade por estado (o bloco "Lista cidades de UF" traz todas) + índices de SP
    per_state: dict[str, str] = {}
    for u in sorted(seeds):
        folder = _state_folder(u)
        if folder and folder not in per_state and u.endswith(".htm"):
            per_state[folder] = u
    extra = [
        GUIA_BASE + p
        for p in (
            "jornais/saopaulo/capital.htm",
            "jornais/saopaulo/interior.htm",
            "jornais/saopaulo/litoral.htm",
            "jornais/saopaulo/grandesp.htm",
        )
    ]
    pages: dict[tuple[str, str], str] = {}
    table_outlets: dict[tuple[str, str], list[dict[str, str]]] = {}
    to_visit = list(per_state.values()) + extra + index_pages
    visited: set[str] = set()
    while to_visit:
        u = to_visit.pop(0)
        if u in visited:
            continue
        visited.add(u)
        try:
            body = guia_get(u)
        except Exception as exc:
            print(f"[WARN] Guia de Mídia {u}: {exc}")
            continue
        index_uf = _index_page_uf(u)
        if index_uf:
            for key, outs in outlets_from_index_table(body, index_uf).items():
                table_outlets.setdefault(key, []).extend(outs)
        blocks = re.findall(r'class="jb-cidades".*?</div>', body, re.S) or [body]
        for block in blocks:
            for href, text in _anchor_pairs(block):
                full = urllib.parse.urljoin(u, href)
                folder = _state_folder(full)
                if not folder or not text or not full.endswith(".htm"):
                    continue
                key = (STATE_FOLDERS[folder], normalize_text(_city_name_from_anchor(text)))
                pages.setdefault(key, full)
                # Estado ainda sem lista lida (página-semente era índice): visita uma cidade dele
                if folder not in per_state:
                    per_state[folder] = full
                    to_visit.append(full)
    return pages, table_outlets


def find_city_page(pages: dict[tuple[str, str], str], uf: str, nome: str, slug: str) -> str | None:
    """Nome exato; senão nome mais longo do Guia ("Caxias" -> "Caxias do Maranhão"); senão URL padrão."""
    norm = normalize_text(nome)
    if (uf, norm) in pages:
        return pages[(uf, norm)]
    longer = sorted((k[1] for k in pages if k[0] == uf and k[1].startswith(norm + " ")), key=len)
    if longer:
        return pages[(uf, longer[0])]
    folder = next((f for f, u in STATE_FOLDERS.items() if u == uf), None)
    name_slug = slug.rsplit("-", 1)[0]
    for path in (
        f"{folder}/jornais-de-{name_slug}.htm",
        f"{folder}/jornais-{name_slug}.htm",
        f"{folder}/jornais-de-{slug}.htm",
        f"{folder}/jornais-{slug}.htm",
    ):
        try:
            guia_get(GUIA_BASE + path)
            return GUIA_BASE + path
        except urllib.error.HTTPError:
            continue
        except Exception:
            break
    return None


def _is_news_outlet(href: str) -> bool:
    if not href.startswith("http"):
        return False
    host = urllib.parse.urlparse(href).netloc.lower()
    return not (
        not host
        or "guiademidia" in host
        or host.endswith(EXCLUDED_HOST_SUFFIXES)
        or any(host == h or host.endswith("." + h) for h in EXCLUDED_HOSTS)
    )


def outlets_from_city_page(url: str) -> list[dict[str, str]]:
    body = guia_get(url)
    # Páginas de cidade: blocos "lista"; páginas da Grande SP (grande-sp/x.htm) usam tabela
    blocks = re.findall(r'<div class="lista">(.*?)</div>', body, re.S) or re.findall(r"<table.*?</table>", body, re.S)
    seen: set[str] = set()
    out: list[dict[str, str]] = []
    for block in blocks:
        for href, text in _anchor_pairs(block):
            if not _is_news_outlet(href):
                continue
            if href in seen:
                continue
            seen.add(href)
            out.append({"nome": text or urllib.parse.urlparse(href).netloc.lower(), "site": href})
    return out


# ---------------------------------------------------------------------------
# Descoberta e validação de feeds
# ---------------------------------------------------------------------------


def _feed_candidates(site: str, page_html: str) -> list[str]:
    cands: list[str] = []
    for tag in re.findall(r"<link\b[^>]*>", page_html[:300_000], re.I):
        if re.search(r'rel=["\']?alternate', tag, re.I) and re.search(r"application/(rss|atom)\+xml", tag, re.I):
            m = re.search(r'href=["\']([^"\']+)', tag, re.I)
            if m:
                href = html.unescape(m.group(1))
                if "comments" not in href and "/comentarios" not in href:
                    cands.append(urllib.parse.urljoin(site, href))
    parsed = urllib.parse.urlparse(site)
    root = f"{parsed.scheme}://{parsed.netloc}"
    if parsed.netloc.endswith("g1.globo.com"):
        # g1.globo.com/pr/norte-noroeste/cidade/londrina/ -> /rss/g1/pr/norte-noroeste/
        parts = [p for p in parsed.path.split("/") if p]
        if "cidade" in parts:
            parts = parts[: parts.index("cidade")]
        if parts:
            cands.append(f"{root}/rss/g1/{'/'.join(parts)}/")
    path = parsed.path if parsed.path.endswith("/") else parsed.path + "/"
    if path != "/":
        cands.append(f"{root}{path}feed/")
    cands += [f"{root}/feed/", f"{root}/rss", f"{root}/rss.xml", f"{root}/feed"]
    dedup: list[str] = []
    for c in cands:
        if c not in dedup:
            dedup.append(c)
    return dedup


def _parse_date(value: str) -> datetime | None:
    value = (value or "").strip()
    if not value:
        return None
    try:
        dt = parsedate_to_datetime(value)
    except (TypeError, ValueError):
        try:
            dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def validate_feed(url: str, max_age_days: int) -> dict[str, Any] | None:
    try:
        body, final = http_get(url, timeout=15)
        root = ET.fromstring(re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", body).encode("utf-8"))
    except Exception:
        return None
    items, newest = 0, None
    for el in root.iter():
        tag = el.tag.rsplit("}", 1)[-1]
        if tag not in ("item", "entry"):
            continue
        items += 1
        for child in el:
            ctag = child.tag.rsplit("}", 1)[-1]
            if ctag in ("pubDate", "published", "updated", "date"):
                dt = _parse_date(child.text or "")
                if dt and (newest is None or dt > newest):
                    newest = dt
                break
    if items < 3 or newest is None:
        return None
    age_days = (datetime.now(timezone.utc) - newest).total_seconds() / 86400
    if age_days > max_age_days:
        return None
    return {"feed": final, "itens": items, "mais_recente": newest.strftime("%Y-%m-%dT%H:%M:%SZ")}


def discover_feed(outlet: dict[str, str], max_age_days: int) -> dict[str, Any]:
    site = outlet["site"]
    try:
        page_html, final_site = http_get(site, timeout=15)
    except Exception:
        page_html, final_site = "", site
    for cand in _feed_candidates(final_site, page_html)[:8]:
        ok = validate_feed(cand, max_age_days)
        if ok:
            return {**outlet, **ok}
    return {**outlet, "feed": None}


def main() -> int:
    parser = argparse.ArgumentParser(description="Catálogo de feeds diretos de jornais locais (Guia de Mídia).")
    parser.add_argument(
        "--min-pop", type=int, default=100_000, help="Municípios com população >= N (além das capitais)."
    )
    parser.add_argument("--only-city", default="", help="Só esta cidade (slug).")
    parser.add_argument(
        "--max-age-days", type=int, default=14, help="Feed precisa ter item publicado nos últimos N dias."
    )
    parser.add_argument("--workers", type=int, default=16, help="Sites verificados em paralelo (domínios diferentes).")
    args = parser.parse_args()

    dev_vars = load_local_dev_vars()
    sb = SupabaseClient(get_env("SUPABASE_URL", dev_vars), get_env("SUPABASE_SERVICE_ROLE_KEY", dev_vars))
    cities = sb.get_all("/rest/v1/cities?select=slug,nome,uf,capital,populacao&ativa=eq.true", order="slug")
    targets = [
        c for c in cities if c["capital"] or int(c.get("populacao") or 0) >= args.min_pop or c["slug"] == "maringa-pr"
    ]
    if args.only_city:
        targets = [c for c in targets if c["slug"] == args.only_city]

    print("Lendo as listas de cidades do Guia de Mídia...")
    pages, table_outlets = discover_city_pages()
    print(f"  páginas de cidade encontradas: {len(pages)} | cidades nas tabelas dos estados: {len(table_outlets)}")

    catalog: dict[str, Any] = {}
    missing: list[str] = []
    outlets_by_city: dict[str, list[dict[str, str]]] = {}
    for c in targets:
        url = find_city_page(pages, c["uf"], c["nome"], c["slug"])
        from_table = table_outlets.get((c["uf"], normalize_text(c["nome"])), [])
        outs: list[dict[str, str]] = []
        if url:
            try:
                outs = outlets_from_city_page(url)
            except Exception as exc:
                print(f"[WARN] {c['slug']}: {exc}")
        known = {o["site"] for o in outs}
        outs += [o for o in from_table if o["site"] not in known]
        if not outs:
            missing.append(c["slug"])
            continue
        outlets_by_city[c["slug"]] = outs
        catalog[c["slug"]] = {"pagina": url or "(tabela da página do estado)"}
    total_outlets = sum(len(v) for v in outlets_by_city.values())
    print(f"  cidades com página: {len(catalog)} | sem página no Guia: {len(missing)} | veículos: {total_outlets}")

    # Um site pode aparecer em várias cidades: verifica uma vez só
    unique_sites = {o["site"]: o for outs in outlets_by_city.values() for o in outs}
    print(f"Descobrindo feeds de {len(unique_sites)} sites ({args.workers} em paralelo)...")
    results: dict[str, dict[str, Any]] = {}
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        for idx, res in enumerate(pool.map(lambda o: discover_feed(o, args.max_age_days), unique_sites.values()), 1):
            results[res["site"]] = res
            if idx % 200 == 0:
                print(f"  {idx}/{len(unique_sites)}")

    with_feed = 0
    for slug, outs in outlets_by_city.items():
        veiculos, sem_feed = [], []
        feeds_da_cidade: set[str] = set()
        for o in outs:
            r = results.get(o["site"]) or {}
            if r.get("feed") in feeds_da_cidade:
                continue  # mesmo feed listado com outro nome (ex.: G1 regional)
            if r.get("feed"):
                feeds_da_cidade.add(r["feed"])
                veiculos.append(
                    {
                        "nome": o["nome"],
                        "site": o["site"],
                        "feed": r["feed"],
                        "itens": r["itens"],
                        "mais_recente": r["mais_recente"],
                    }
                )
            else:
                sem_feed.append({"nome": o["nome"], "site": o["site"]})
        catalog[slug].update({"veiculos": veiculos, "sem_feed": sem_feed})
        with_feed += 1 if veiculos else 0

    out = {
        "_comentario": "Gerado por scripts/build_local_feeds_catalog.py a partir de guiademidia.com.br. "
        "Feeds validados: >= 3 itens e item recente.",
        "gerado_em": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "sem_pagina_no_guia": sorted(missing),
        "cidades": dict(sorted(catalog.items())),
    }
    if not args.only_city:
        OUTPUT_FILE.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    n_feeds = len({v["feed"] for c in catalog.values() for v in c.get("veiculos", [])})
    print(f"\nCidades com pelo menos 1 feed: {with_feed}/{len(targets)} | feeds únicos: {n_feeds}")
    if args.only_city:
        print(json.dumps(out["cidades"], ensure_ascii=False, indent=1)[:3000])
    else:
        print(f"Gravado em {OUTPUT_FILE}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
