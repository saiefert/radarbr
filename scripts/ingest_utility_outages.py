#!/usr/bin/env python3
"""
RadarBR — Cortes de água e luz direto das concessionárias (escopo 'servicos', sem LLM).

Fontes oficiais e estruturadas (levantamento de 2026-12-01; as demais concessionárias bloqueiam robôs ou não
publicam consulta):
  - Sanepar (água, PR): mapa público de paradas (ArcGIS), uma feição por parada com o POLÍGONO da área afetada,
    previsão de início/fim/normalização, situação e motivo.
  - Celesc (energia, SC): avisos de desligamento por município (formulário sem captcha), com bairro, ruas e
    faixa de numeração, início e fim.

Sanepar: cada parada vira uma ocorrência na cidade coberta onde cai a maior parte da área, com a lista de bairros
afetados (cruzando o polígono com os desenhos dos bairros) e o desenho simplificado da área.
Celesc: desligamentos com a mesma causa e horário no município viram uma ocorrência com os bairros e as ruas.

Uso:
  python scripts/ingest_utility_outages.py --dry-run   # baixa, cruza e mostra, sem gravar
  python scripts/ingest_utility_outages.py             # grava no Supabase
"""

from __future__ import annotations

import argparse
import hashlib
import html
import json
import math
import re
import sys
import time
import urllib.parse
import urllib.request
from collections.abc import Iterable
from datetime import datetime, timedelta, timezone
from typing import Any

from radarbr_lib import (
    DATA_CACHE_DIR,
    DEFAULT_USER_AGENT,
    SupabaseClient,
    get_env,
    load_local_dev_vars,
    load_monitored_cities,
    normalize_text,
    read_json_gz_cache,
    write_json_gz_cache,
)

SANEPAR_QUERY_URL = "https://server.sanepar.com.br/server/rest/services/Agua/manobras_site/MapServer/0/query"
SANEPAR_PUBLIC_LINK = "https://www.sanepar.com.br/esta-sem-agua"
IBGE_MALHA_URL = (
    "https://servicodados.ibge.gov.br/api/v3/malhas/municipios/{codigo}"
    "?formato=application/vnd.geo%2Bjson&qualidade=intermediaria"
)
BRT = timezone(timedelta(hours=-3))  # Paraná: horário de Brasília, sem horário de verão

SANEPAR_SITUACAO = {1: "programada", 2: "em andamento", 3: "concluída"}
MAX_DURATION_HOURS = 72  # cadastros de "obra" que duram anos não são corte de água
WINDOW_PAST_DAYS = 2
WINDOW_FUTURE_DAYS = 7  # Celesc publica ~2 semanas: só o que vale para os próximos dias
SAMPLE_GRID = 24  # 24 x 24 pontos sobre a área: bairros e município pela fração da área
MIN_BAIRRO_SHARE = 0.04  # bairro com menos de 4% da área (raspão de borda) não entra na lista


# --------------------------------------------------------------------------------------------- geometria


def ring_contains(ring: list[list[float]], x: float, y: float) -> bool:
    inside = False
    j = len(ring) - 1
    for i in range(len(ring)):
        xi, yi = ring[i][0], ring[i][1]
        xj, yj = ring[j][0], ring[j][1]
        if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / ((yj - yi) or 1e-15) + xi:
            inside = not inside
        j = i
    return inside


def polygons_of(geom: dict[str, Any] | None) -> list[list[list[list[float]]]]:
    """GeoJSON Polygon/MultiPolygon -> lista de polígonos (cada um: [anel externo, buracos...])."""
    if not geom:
        return []
    if geom.get("type") == "Polygon":
        return [geom["coordinates"]]
    if geom.get("type") == "MultiPolygon":
        return list(geom["coordinates"])
    return []


def geom_contains(geom: dict[str, Any], x: float, y: float) -> bool:
    for poly in polygons_of(geom):
        if poly and ring_contains(poly[0], x, y) and not any(ring_contains(h, x, y) for h in poly[1:]):
            return True
    return False


def geom_bbox(geom: dict[str, Any]) -> tuple[float, float, float, float]:
    xs = [p[0] for poly in polygons_of(geom) for ring in poly for p in ring]
    ys = [p[1] for poly in polygons_of(geom) for ring in poly for p in ring]
    return (min(xs), min(ys), max(xs), max(ys)) if xs else (0.0, 0.0, 0.0, 0.0)


def in_bbox(b: tuple[float, float, float, float], x: float, y: float) -> bool:
    return b[0] <= x <= b[2] and b[1] <= y <= b[3]


def signed_area(ring: list[list[float]]) -> float:
    return sum(ring[i][0] * ring[i + 1][1] - ring[i + 1][0] * ring[i][1] for i in range(len(ring) - 1)) / 2.0


def esri_rings_to_geojson(rings: list[list[list[float]]]) -> dict[str, Any] | None:
    """Anéis do ArcGIS (externos no sentido horário, buracos no anti-horário) -> GeoJSON."""
    outers: list[list[list[list[float]]]] = []
    holes: list[list[list[float]]] = []
    for ring in rings or []:
        if len(ring) < 4:
            continue
        (outers.append([ring]) if signed_area(ring) < 0 else holes.append(ring))
    if not outers:  # sentido invertido: trata todos como externos
        outers = [[r] for r in rings if len(r) >= 4]
        holes = []
    for hole in holes:
        x, y = hole[0][0], hole[0][1]
        owner = next((o for o in outers if ring_contains(o[0], x, y)), None)
        if owner is not None:
            owner.append(hole)
    if not outers:
        return None
    return (
        {"type": "Polygon", "coordinates": outers[0]}
        if len(outers) == 1
        else {"type": "MultiPolygon", "coordinates": outers}
    )


def sample_points(geom: dict[str, Any], grid: int = SAMPLE_GRID) -> list[tuple[float, float]]:
    """Pontos de uma grade regular que caem dentro da área (densifica se a área for estreita)."""
    x0, y0, x1, y1 = geom_bbox(geom)
    pts: list[tuple[float, float]] = []
    for n in (grid, grid * 3):
        dx, dy = (x1 - x0) / n, (y1 - y0) / n
        pts = [
            (x0 + (i + 0.5) * dx, y0 + (j + 0.5) * dy)
            for i in range(n)
            for j in range(n)
            if geom_contains(geom, x0 + (i + 0.5) * dx, y0 + (j + 0.5) * dy)
        ]
        if len(pts) >= 30:
            break
    return pts


def _dp(points: list[list[float]], tol: float) -> list[list[float]]:
    if len(points) < 3:
        return points
    (x0, y0), (x1, y1) = points[0][:2], points[-1][:2]
    dx, dy = x1 - x0, y1 - y0
    norm = math.hypot(dx, dy)
    idx, dmax = 0, -1.0
    for i in range(1, len(points) - 1):
        px, py = points[i][0], points[i][1]
        # Anel fechado (início == fim): distância ao ponto, não a uma "reta" de comprimento zero
        d = abs(dy * px - dx * py + x1 * y0 - y1 * x0) / norm if norm else math.hypot(px - x0, py - y0)
        if d > dmax:
            idx, dmax = i, d
    if dmax <= tol:
        return [points[0], points[-1]]
    return _dp(points[: idx + 1], tol)[:-1] + _dp(points[idx:], tol)


def simplify_geom(geom: dict[str, Any], tol: float = 0.00015, decimals: int = 5) -> dict[str, Any]:
    """Douglas-Peucker por anel (~15 m) e 5 casas decimais: a área vai na API de cada aviso."""
    out = []
    for poly in polygons_of(geom):
        rings = []
        for ring in poly:
            simple = _dp([list(p[:2]) for p in ring], tol)
            if len(simple) >= 4:
                rings.append([[round(p[0], decimals), round(p[1], decimals)] for p in simple])
        if rings:
            out.append(rings)
    if len(out) == 1:
        return {"type": "Polygon", "coordinates": out[0]}
    return {"type": "MultiPolygon", "coordinates": out}


# ---------------------------------------------------------------------------------------- cruzamento


class AreaIndex:
    """Municípios cobertos (malha do IBGE) e bairros com desenho, para cruzar com a área de uma parada."""

    def __init__(
        self,
        cities: list[dict[str, Any]],
        muni_geoms: dict[str, dict[str, Any]],
        neighborhoods: Iterable[dict[str, Any]],
    ) -> None:
        self.cities = {c["slug"]: c for c in cities}
        self.munis = [(slug, g, geom_bbox(g)) for slug, g in muni_geoms.items() if slug in self.cities]
        self.bairros: dict[str, list[tuple[str, dict[str, Any], tuple[float, float, float, float]]]] = {}
        for n in neighborhoods:
            g = n.get("polygon_json")
            if g and n.get("city_slug") in self.cities:
                self.bairros.setdefault(n["city_slug"], []).append((n["nome_exibicao"], g, geom_bbox(g)))

    def city_at(self, x: float, y: float) -> str | None:
        return next((s for s, g, b in self.munis if in_bbox(b, x, y) and geom_contains(g, x, y)), None)

    def bairro_at(self, city_slug: str, x: float, y: float) -> str | None:
        return next(
            (n for n, g, b in self.bairros.get(city_slug, []) if in_bbox(b, x, y) and geom_contains(g, x, y)), None
        )

    def locate(self, geom: dict[str, Any]) -> dict[str, Any] | None:
        """Cidade coberta com a maior parte da área, bairros afetados (do maior para o menor) e um ponto da área."""
        pts = sample_points(geom)
        if not pts:
            return None
        by_city: dict[str, list[tuple[float, float]]] = {}
        for x, y in pts:
            slug = self.city_at(x, y)
            if slug:
                by_city.setdefault(slug, []).append((x, y))
        if not by_city:
            return None
        slug, cpts = max(by_city.items(), key=lambda kv: len(kv[1]))
        counts: dict[str, int] = {}
        for x, y in cpts:
            b = self.bairro_at(slug, x, y)
            if b:
                counts[b] = counts.get(b, 0) + 1
        minimum = max(2, math.ceil(MIN_BAIRRO_SHARE * len(cpts)))
        bairros = [b for b, n in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0])) if n >= minimum]
        if not bairros and counts:  # área pequena: fica o bairro dominante
            bairros = [max(counts.items(), key=lambda kv: kv[1])[0]]
        mx = sum(p[0] for p in cpts) / len(cpts)
        my = sum(p[1] for p in cpts) / len(cpts)
        px, py = min(cpts, key=lambda p: (p[0] - mx) ** 2 + (p[1] - my) ** 2)  # ponto da área mais perto do centro
        return {"city": self.cities[slug], "bairros": bairros, "lat": round(py, 6), "lng": round(px, 6)}


# --------------------------------------------------------------------------------------------- Sanepar


def _http_json(url: str, timeout: int = 40) -> Any:
    req = urllib.request.Request(url, headers={"User-Agent": DEFAULT_USER_AGENT, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def fetch_sanepar(page: int = 100) -> list[dict[str, Any]]:
    """Todas as paradas do mapa da Sanepar (paginado), com geometria em WGS84."""
    out: list[dict[str, Any]] = []
    offset = 0
    while True:
        params = {
            "where": "1=1",
            "outFields": "*",
            "returnGeometry": "true",
            "outSR": "4326",
            "geometryPrecision": "6",
            "orderByFields": "objectid",
            "resultOffset": str(offset),
            "resultRecordCount": str(page),
            "f": "json",
        }
        data = _http_json(f"{SANEPAR_QUERY_URL}?{urllib.parse.urlencode(params)}")
        feats = data.get("features") or []
        out.extend(feats)
        if not feats or not data.get("exceededTransferLimit"):
            return out
        offset += len(feats)


def _parse_br(raw: str | None) -> datetime | None:
    try:
        return datetime.strptime(str(raw or "").strip(), "%d/%m/%Y %H:%M").replace(tzinfo=BRT)
    except ValueError:
        return None


def _join_names(names: list[str], max_names: int = 3) -> str:
    if len(names) <= max_names:
        return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " e " + names[-1]
    return f"{len(names)} bairros"


def build_sanepar_row(feat: dict[str, Any], index: AreaIndex, now: datetime) -> dict[str, Any] | None:
    a = feat.get("attributes") or {}
    ini = _parse_br(a.get("man_previsao_inicio"))
    fim = _parse_br(a.get("man_previsao_fim"))
    norm = _parse_br(a.get("man_normalizacao_realizado")) or _parse_br(a.get("man_normalizacao_previsao")) or fim
    protocolo = str(a.get("man_protocolo") or "").strip()
    if not (ini and fim and protocolo):
        return None
    if (fim - ini).total_seconds() > MAX_DURATION_HOURS * 3600:
        return None
    if not (now - timedelta(days=WINDOW_PAST_DAYS) <= ini <= now + timedelta(days=WINDOW_FUTURE_DAYS)):
        return None
    geom = esri_rings_to_geojson((feat.get("geometry") or {}).get("rings") or [])
    if not geom:
        return None
    loc = index.locate(geom)
    if not loc:
        return None  # fora das cidades cobertas

    city = loc["city"]
    bairros: list[str] = loc["bairros"]
    motivo = " ".join(str(a.get("man_motivo") or "").split())
    situacao = SANEPAR_SITUACAO.get(int(a.get("man_situacao") or 0), "")
    emergencial = "EMERGENCIAL" in motivo.upper()
    onde = f"em {_join_names(bairros)}" if bairros else f"em {city['nome']}"
    if bairros and len(bairros) > 3:
        onde += f" de {city['nome']}"
    if emergencial:
        titulo = f"Falta d'água por manutenção emergencial {onde}"
    elif "PROGRAMADA" in motivo.upper():
        titulo = f"Falta d'água programada {onde}"
    else:
        titulo = f"Interrupção no abastecimento de água {onde}"

    fmt = lambda d: d.strftime("%d/%m %H:%M")  # noqa: E731
    resumo = (
        f"{motivo.capitalize()}. Previsão: {fmt(ini)} a {fmt(fim)}; normalização até {fmt(norm)}"
        + (f" ({situacao})" if situacao else "")
        + (f". Bairros afetados: {', '.join(bairros)}" if len(bairros) > 1 else "")
        + ". Fonte: mapa de paradas da Sanepar."
    )
    return {
        "id": f"sanepar-{protocolo}",
        "city_slug": city["slug"],
        "escopo": "servicos",
        "esfera": "municipal",
        "tipo": "falta_agua",
        "titulo": titulo[:280],
        "resumo": resumo[:1200],
        "data_hora_utc": ini.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "data_local": ini.strftime("%Y-%m-%d"),
        "hora_local": ini.strftime("%H:%M"),
        "data_fim_local": norm.strftime("%Y-%m-%d"),
        "hora_fim_local": norm.strftime("%H:%M"),
        "cidade_nome": city["nome"],
        "uf": "PR",
        "bairro": bairros[0] if bairros else "",
        "bairros_afetados": bairros,
        "area_json": simplify_geom(geom),
        "endereco": "",
        "lat": loc["lat"],
        "lng": loc["lng"],
        "precisao": "bairro" if bairros else "cidade",
        "geo_fonte": "manual",
        "origem": "concessionaria",
        "fonte_principal": "Sanepar",
        "link_principal": SANEPAR_PUBLIC_LINK,
        "extra_json": {"sanepar": {"protocolo": protocolo, "situacao": situacao, "loc_codigo": a.get("loc_codigo")}},
    }


# ---------------------------------------------------------------------------------------------- Celesc

CELESC_URL = "https://avisodesligamento.celesc.com.br/"
CELESC_PUBLIC_LINK = "https://www.celesc.com.br/avisos-de-desligamentos"
_CELESC_BAIRRO_RE = re.compile(
    r"<strong>\s*Bairro\s*:\s*(.*?)<BR>\s*</strong>(.*?)(?=<HR>|</pre>|<strong>\s*Bairro\s*:)", re.S | re.I
)
_CELESC_CAUSA_RE = re.compile(r"Causa\s*:\s*(.*?)</font>", re.S | re.I)
_CELESC_END_RE = re.compile(
    r"End\.:\s*(.*?),\s*a partir do numero\s*(\d+)\s*ate\s*(\d+)\s*</font>\s*<BR>\s*"
    r"Inicio:\s*(\d{2}/\d{2}/\d{4} \d{2}:\d{2})\s*Final:\s*(\d{2}/\d{2}/\d{4} \d{2}:\d{2})",
    re.S | re.I,
)
_STOP = {"de", "da", "do", "das", "dos", "e"}
_STREET_PREFIX = {
    "R": "R.",
    "AV": "Av.",
    "TV": "Tv.",
    "SV": "Servidão",
    "RD": "Rod.",
    "EST": "Estr.",
    "AL": "Al.",
    "PC": "Pç.",
}


def celesc_key(name: str) -> str:
    """Nome do município como a Celesc escreve ("BALN. CAMBORIU", "S.FRANCISCO DO SUL") -> chave normalizada."""
    return normalize_text(name.upper().replace("BALN.", "BALNEARIO ").replace("S.", "SAO "))


def _title(s: str, lead: bool = True) -> str:
    """Capitaliza as palavras; preposições ficam minúsculas (também no começo quando lead=False: 'R. das ...')."""
    words = " ".join(s.split()).lower().split(" ")
    return " ".join(w if (w in _STOP and (i or not lead)) else w[:1].upper() + w[1:] for i, w in enumerate(words) if w)


def _street(raw: str) -> str:
    parts = " ".join(raw.split()).split(" ", 1)
    if len(parts) == 2 and parts[0].upper() in _STREET_PREFIX:
        return f"{_STREET_PREFIX[parts[0].upper()]} {_title(parts[1], lead=False)}"
    return _title(raw)


def _causa(raw: str) -> tuple[str, bool]:
    """'- PROG. - MANUTENC?O PREVENTIVA' -> ('manutenção preventiva', programado). O site perde o 'ÇÃ'."""
    text = html.unescape(re.sub(r"<[^>]+>", " ", raw))
    programado = "PROG" in text.upper()
    text = re.sub(r"^[\s\-]*(PROG\.?)?[\s\-]*", "", text, flags=re.I).strip(" -")
    text = text.lower().replace("c?o", "ção").replace("c?es", "ções").replace("?", "")
    return " ".join(text.split()), programado


_ABBREV = {
    "JD": "JARDIM",
    "LT": "LOTEAMENTO",
    "PQ": "PARQUE",
    "RES": "RESIDENCIAL",
    "VL": "VILA",
    "CJ": "CONJUNTO",
    "STA": "SANTA",
    "STO": "SANTO",
    "PRQ": "PARQUE",
    "LOT": "LOTEAMENTO",
}


def clean_celesc_bairro(raw: str, city_name: str = "") -> str:
    """'REAL PARQUE - S J', 'AREA INDUSTRIAL LAG*', 'CENTRO-LAG*', 'PALHOCA - CENTRO', 'JD ELDORADO' ->
    'REAL PARQUE', 'AREA INDUSTRIAL', 'CENTRO', 'CENTRO', 'JARDIM ELDORADO' (siglas da cidade e prefixo saem)."""
    text = re.sub(r"[\s-]*\b[A-Z]{1,4}\*", " ", html.unescape(raw).upper())  # sigla marcada com * ("LAG*")
    city = normalize_text(city_name)
    parts = [p.strip() for p in re.split(r"\s*-\s*", text) if p.strip()]
    keep = [p for p in parts if len(p.replace(" ", "")) > 3 and normalize_text(p) != city] or parts[:1]
    words = " ".join(keep).split()
    return " ".join(_ABBREV.get(w, w) for w in words)


def parse_celesc(page: str, city_name: str = "") -> list[dict[str, Any]]:
    """Página de um município -> uma linha por rua: bairro, causa, rua, faixa de números, início e fim."""
    out = []
    for raw_bairro, body in _CELESC_BAIRRO_RE.findall(page):
        bairro = clean_celesc_bairro(raw_bairro, city_name)
        m = _CELESC_CAUSA_RE.search(body)
        causa, programado = _causa(m.group(1)) if m else ("", False)
        for rua, de, ate, ini, fim in _CELESC_END_RE.findall(body):
            out.append(
                {
                    "bairro": bairro,
                    "causa": causa,
                    "programado": programado,
                    "rua": _street(rua),
                    "de": int(de),
                    "ate": int(ate),
                    "ini": _parse_br(ini),
                    "fim": _parse_br(fim),
                }
            )
    return [r for r in out if r["ini"] and r["fim"]]


def _name_tokens(s: str) -> list[str]:
    return [t for t in normalize_text(s).split() if t not in _STOP]


def match_neighbourhood(raw: str, candidates: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Bairro abreviado da Celesc ('ARMACAO PANT SUL') -> bairro do banco ('Armação do Pântano do Sul'):
    igual, ou cada palavra da Celesc é começo de uma palavra do nome (o nome mais curto vence)."""
    key = normalize_text(raw)
    tokens = _name_tokens(raw)
    best, best_extra = None, 99
    for c in candidates:
        for name in c["names"]:
            if normalize_text(name) == key:
                return c
            ct = _name_tokens(name)
            if not tokens or not ct:
                continue
            pool = list(ct)
            ok = True
            for t in tokens:
                hit = next((x for x in pool if x.startswith(t)), None)
                if hit is None:
                    ok = False
                    break
                pool.remove(hit)
            if ok and len(pool) < best_extra:
                best, best_extra = c, len(pool)
    return best


def build_celesc_rows(
    city: dict[str, Any], entries: list[dict[str, Any]], candidates: list[dict[str, Any]], now: datetime
) -> list[dict[str, Any]]:
    """Um desligamento = mesma causa e mesmo horário no município, com os bairros e as ruas atingidas."""
    jobs: dict[tuple, list[dict[str, Any]]] = {}
    for e in entries:
        if now - timedelta(days=WINDOW_PAST_DAYS) <= e["ini"] <= now + timedelta(days=WINDOW_FUTURE_DAYS):
            jobs.setdefault((e["ini"], e["fim"], e["causa"], e["programado"]), []).append(e)
    rows = []
    for (ini, fim, causa, programado), items in sorted(jobs.items(), key=lambda kv: kv[0][0]):
        bairros: list[str] = []
        located = None
        for e in items:
            hit = match_neighbourhood(e["bairro"], candidates)
            name = hit["display"] if hit else _title(e["bairro"])
            if name not in bairros:
                bairros.append(name)
            if hit and located is None:
                located = hit
        ruas = []
        for e in items:
            faixa = f"nº {e['de']} a {e['ate']}" if e["ate"] > e["de"] else (f"nº {e['de']}" if e["de"] else "")
            label = f"{e['rua']} ({faixa})" if faixa else e["rua"]
            if label not in ruas:
                ruas.append(label)
        onde = f"em {_join_names(bairros)}" + (f" de {city['nome']}" if len(bairros) > 3 else "")
        titulo = f"Desligamento {'programado ' if programado else ''}de energia {onde}"
        dia = ini.strftime("%d/%m")
        horario = (
            f"das {ini.strftime('%H:%M')} às {fim.strftime('%H:%M')} de {dia}"
            if fim.date() == ini.date()
            else f"de {ini.strftime('%d/%m %H:%M')} a {fim.strftime('%d/%m %H:%M')}"
        )
        resumo = (
            f"{(causa or 'desligamento').capitalize()} {horario}. "
            f"Ruas: {'; '.join(ruas[:8])}{f' e mais {len(ruas) - 8}' if len(ruas) > 8 else ''}. "
            "A Celesc avisa que o desligamento pode ser cancelado com tempo ruim. Fonte: avisos de desligamento da Celesc."
        )
        digest = hashlib.md5(f"{causa}|{programado}".encode()).hexdigest()[:6]
        rows.append(
            {
                "id": f"celesc-{city['slug']}-{ini.strftime('%Y%m%d%H%M')}-{fim.strftime('%Y%m%d%H%M')}-{digest}",
                "city_slug": city["slug"],
                "escopo": "servicos",
                "esfera": "municipal",
                "tipo": "falta_energia",
                "titulo": titulo[:280],
                "resumo": resumo[:1200],
                "data_hora_utc": ini.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "data_local": ini.strftime("%Y-%m-%d"),
                "hora_local": ini.strftime("%H:%M"),
                "data_fim_local": fim.strftime("%Y-%m-%d"),
                "hora_fim_local": fim.strftime("%H:%M"),
                "cidade_nome": city["nome"],
                "uf": "SC",
                "bairro": bairros[0] if bairros else "",
                "bairros_afetados": bairros,
                "area_json": None,
                "endereco": ruas[0][:300] if len(ruas) == 1 else "",
                "lat": located["lat"] if located else city.get("lat"),
                "lng": located["lng"] if located else city.get("lng"),
                "precisao": "bairro" if located else "cidade",
                "geo_fonte": "manual",
                "origem": "concessionaria",
                "fonte_principal": "Celesc",
                "link_principal": CELESC_PUBLIC_LINK,
                "extra_json": {"celesc": {"ruas": len(ruas), "causa": causa}},
            }
        )
    return rows


def _http_text(url: str, data: dict[str, str] | None = None, timeout: int = 40) -> str:
    body = urllib.parse.urlencode(data).encode() if data else None
    req = urllib.request.Request(url, data=body, headers={"User-Agent": DEFAULT_USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("latin-1", errors="replace")


def fetch_celesc_options() -> dict[str, str]:
    """Municípios do formulário (só aparecem os que têm desligamento programado) -> valor a enviar."""
    page = _http_text(CELESC_URL)
    return {celesc_key(v): v for v in re.findall(r'<option value="([^"]+)"', page) if v.strip()}


# ---------------------------------------------------------------------------------------------- main


def fetch_muni_geoms(cities: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for c in cities:
        code = str(c.get("codigo_ibge") or "").strip()
        if not code:
            continue
        try:
            data = _http_json(IBGE_MALHA_URL.format(codigo=code))
            out[c["slug"]] = data["features"][0]["geometry"]
        except Exception as exc:  # uma cidade sem malha não derruba as outras
            print(f"  [aviso] malha do IBGE indisponível para {c['slug']}: {str(exc)[:120]}")
    return out


def _load_cached_sanepar_neighborhoods(
    sb: SupabaseClient, city_slugs: list[str], ttl_hours: int = 168
) -> list[dict[str, Any]]:
    """Polígonos de bairros do PR (vários MB de GeoJSON): cache persistente de 7 dias em data_cache/."""
    if not city_slugs:
        return []
    ordered = sorted(set(city_slugs))
    sig = hashlib.sha1(",".join(ordered).encode("utf-8")).hexdigest()[:12]
    cache_path = DATA_CACHE_DIR / "neighborhoods" / f"sanepar_pr_poly_{sig}_v1.json.gz"
    cached = read_json_gz_cache(cache_path, max(1, ttl_hours) * 3600)
    if isinstance(cached, list):
        return cached
    slugs_csv = ",".join(ordered)
    rows = sb.get_all(
        f"/rest/v1/neighborhoods?select=city_slug,nome_exibicao,polygon_json&city_slug=in.({slugs_csv})&polygon_json=not.is.null",
        order="id",
    )
    if isinstance(rows, list):
        write_json_gz_cache(cache_path, rows)
    return rows


def _load_cached_celesc_neighborhoods(sb: SupabaseClient, city_slug: str, ttl_hours: int = 168) -> list[dict[str, Any]]:
    """Bairros de SC para Celesc com cache persistente de 7 dias em data_cache/."""
    cache_path = DATA_CACHE_DIR / "neighborhoods" / f"{city_slug}.json.gz"
    cached = read_json_gz_cache(cache_path, max(1, ttl_hours) * 3600)
    if isinstance(cached, list):
        return cached
    rows = sb.get_all(
        f"/rest/v1/neighborhoods?select=id,nome_normalizado,nome_exibicao,lat,lng,aliases&city_slug=eq.{urllib.parse.quote(city_slug)}",
        order="id",
    )
    if isinstance(rows, list):
        write_json_gz_cache(cache_path, rows)
    return rows


def collect_sanepar(
    sb: SupabaseClient, monitored: list[dict[str, Any]], now: datetime
) -> tuple[list[dict[str, Any]], int]:
    cities_pr = [c for c in monitored if c.get("uf") == "PR"]
    muni = fetch_muni_geoms(cities_pr)
    nbs = _load_cached_sanepar_neighborhoods(sb, [c["slug"] for c in cities_pr])
    index = AreaIndex(cities_pr, muni, nbs)
    feats = fetch_sanepar()
    rows = [r for r in (build_sanepar_row(f, index, now) for f in feats) if r]
    print(
        f"Sanepar: {len(feats)} paradas no mapa | {len(rows)} nas {len(cities_pr)} cidades cobertas do PR e na janela"
    )
    return rows, len(feats)


def collect_celesc(
    sb: SupabaseClient, monitored: list[dict[str, Any]], now: datetime
) -> tuple[list[dict[str, Any]], int]:
    cities_sc = {normalize_text(c["nome"]): c for c in monitored if c.get("uf") == "SC"}
    options = fetch_celesc_options()
    targets = [(cities_sc[k], v) for k, v in options.items() if k in cities_sc]
    rows: list[dict[str, Any]] = []
    lidos = 0
    for city, value in targets:
        time.sleep(1.0)  # uma consulta por segundo: o sistema da Celesc é simples
        entries = parse_celesc(_http_text(CELESC_URL, {"munic": value, "Submit": "OK"}), city["nome"])
        lidos += len(entries)
        nbs = _load_cached_celesc_neighborhoods(sb, city["slug"])
        candidates = [
            {
                "display": n["nome_exibicao"],
                "lat": n["lat"],
                "lng": n["lng"],
                "names": [n["nome_exibicao"], n["nome_normalizado"], *(n.get("aliases") or [])],
            }
            for n in nbs
        ]
        rows += build_celesc_rows(city, entries, candidates, now)
    print(f"Celesc: {len(targets)} cidades cobertas com aviso | {lidos} ruas | {len(rows)} desligamentos na janela")
    return rows, lidos


NEW_COLUMNS = ("bairros_afetados", "area_json")


def upsert_rows(sb: SupabaseClient, rows: list[dict[str, Any]]) -> None:
    """Grava; se o schema.sql ainda não tem as colunas novas, grava sem elas (o bairro principal continua)."""
    try:
        sb.upsert("occurrences", "id", rows)
    except RuntimeError as exc:
        if not any(col in str(exc) for col in NEW_COLUMNS):
            raise
        print(
            "  [aviso] colunas bairros_afetados/area_json ausentes: aplique o supabase/schema.sql. Gravando sem elas."
        )
        sb.upsert("occurrences", "id", [{k: v for k, v in r.items() if k not in NEW_COLUMNS} for r in rows])


def remove_cancelled(sb: SupabaseClient, fetched: dict[str, set[str]], now: datetime) -> int:
    """Corte futuro que sumiu da fonte foi cancelado (a Celesc cancela com tempo ruim; a Sanepar tira do mapa).
    Só olha as fontes que responderam nesta execução e só o que ainda não começou."""
    removed = 0
    now_utc = now.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    for prefix, seen in fetched.items():
        stored = sb.get_all(
            f"/rest/v1/occurrences?select=id&origem=eq.concessionaria&id=like.{prefix}*&data_hora_utc=gt.{now_utc}",
            order="id",
        )
        gone = [r["id"] for r in stored if r["id"] not in seen]
        for i in range(0, len(gone), 80):
            chunk = ",".join(urllib.parse.quote(x, safe="") for x in gone[i : i + 80])
            sb.request(f"/rest/v1/occurrences?id=in.({chunk})", method="DELETE", prefer="return=minimal")
        removed += len(gone)
    return removed


def main() -> int:
    parser = argparse.ArgumentParser(description="RadarBR — cortes de água/luz das concessionárias (escopo servicos).")
    parser.add_argument("--dry-run", action="store_true", help="Não grava no Supabase.")
    parser.add_argument("--min-pop", type=int, default=100_000, help="Mesmo critério de cidades monitoradas do INMET.")
    parser.add_argument("--worker-name", default="local-concessionarias", help="Nome do worker em ingestion_runs.")
    args = parser.parse_args()

    dev_vars = load_local_dev_vars()
    sb_url, sb_key = get_env("SUPABASE_URL", dev_vars), get_env("SUPABASE_SERVICE_ROLE_KEY", dev_vars)
    if not sb_url or not sb_key:
        print("Erro: defina SUPABASE_URL e SUPABASE_SERVICE_ROLE_KEY.", file=sys.stderr)
        return 1
    sb = SupabaseClient(sb_url, sb_key)
    now = datetime.now(BRT)

    monitored = load_monitored_cities(sb, args.min_pop)
    rows: list[dict[str, Any]] = []
    lidos = 0
    erros: list[str] = []
    fetched: dict[str, set[str]] = {}  # prefixo do id -> ids vistos agora (só das fontes que responderam)
    for name, collect in (("Sanepar", collect_sanepar), ("Celesc", collect_celesc)):
        try:
            got, read = collect(sb, monitored, now)
        except Exception as exc:  # uma concessionária fora do ar não impede a outra
            erros.append(f"{name}: {str(exc)[:200]}")
            print(f"  [erro] {name}: {str(exc)[:200]}")
            continue
        rows += got
        fetched[f"{name.lower()}-"] = {r["id"] for r in got}
        lidos += read
        for r in got:
            n = len(r["bairros_afetados"])
            print(
                f"  + {r['city_slug']:24s} {r['data_local']} {r['hora_local']} | {n:2d} bairro(s) | {r['titulo'][:90]}"
            )

    if args.dry_run or not fetched:
        return 0

    run_id = None
    status = "ok"
    try:
        created = sb.post(
            "/rest/v1/ingestion_runs",
            {"worker_name": args.worker_name, "regiao": "concessionarias", "escopo": "servicos", "status": "running"},
        )
        if isinstance(created, list) and created:
            run_id = created[0].get("run_id")
    except Exception:
        pass
    try:
        if rows:
            upsert_rows(sb, rows)
        cancelados = remove_cancelled(sb, fetched, now)
        if cancelados:
            print(f"  removidos (cancelados ou retirados pela concessionária): {cancelados}")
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
                        "itens_lidos": lidos,
                        "itens_llm": 0,
                        "novos": len(rows),
                        "duplicados": 0,
                        "erros_json": erros,
                    },
                )
            except Exception:
                pass
    print(f"Concluído [{status}] | ocorrências gravadas: {len(rows)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
