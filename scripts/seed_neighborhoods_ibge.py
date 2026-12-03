#!/usr/bin/env python3
"""
RadarBR — Seed Oficial de Bairros das 27 Capitais + Maringá (IBGE Censo 2022).

Baixa diretamente o GeoPackage oficial do IBGE (`BR_bairros_CD2022.gpkg`, 53 MB),
lê via `sqlite3` + `struct` da stdlib (zero dependências externas),
calcula o centróide geográfico de cada bairro oficial pelo envelope/WKB e popula
`public.neighborhoods` preservando registros existentes (`ignore_duplicates=True`).

Capitais sem bairros oficiais no IBGE caem em fallbacks, nesta ordem:
  1. Outra divisão do IBGE (`INTRAMUNICIPAL_FALLBACK`): 96 distritos de São Paulo, 33 RAs de Brasília.
  2. OpenStreetMap via Overpass (ODbL): contornos `admin_level=10` (Goiânia, Palmas) ou, sem contornos,
     só os pontos `place=suburb|neighbourhood|quarter` (Rio Branco, São Luís).

Uso:
  python scripts/seed_neighborhoods_ibge.py --dry-run
  python scripts/seed_neighborhoods_ibge.py --regeocode-recent
  python scripts/seed_neighborhoods_ibge.py --only-city curitiba-pr
"""

from __future__ import annotations

import argparse
import gzip
import json
import math
import os
import re
import sqlite3
import struct
import sys
import tempfile
import time
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from radarbr_lib import (
    DEFAULT_USER_AGENT,
    ROOT_DIR,
    SupabaseClient,
    deterministic_jitter,
    get_env,
    load_local_dev_vars,
    normalize_text,
)

IBGE_BAIRROS_URL = (
    "https://geoftp.ibge.gov.br/organizacao_do_territorio/malhas_territoriais/"
    "malhas_de_setores_censitarios__divisoes_intramunicipais/censo_2022/bairros/gpkg/BR/BR_bairros_CD2022.gpkg"
)
# Malhas estaduais de distritos/subdistritos (o IBGE organiza em UF/<UF>/<UF>_<camada>_CD2022.gpkg)
IBGE_INTRAMUNICIPAL_UF_URL = (
    "https://geoftp.ibge.gov.br/organizacao_do_territorio/malhas_territoriais/"
    "malhas_de_setores_censitarios__divisoes_intramunicipais/censo_2022/{layer}/gpkg/UF/{uf}/{uf}_{layer}_CD2022.gpkg"
)

# OpenStreetMap (ODbL) para capitais sem nenhuma divisão útil no IBGE (Goiânia, Palmas, Rio Branco, São Luís).
# O servidor principal vem primeiro; o espelho cobre quedas e o certificado vencido visto em 2026-11.
OVERPASS_ENDPOINTS = (
    "https://overpass-api.de/api/interpreter",
    "https://maps.mail.ru/osm/tools/overpass/api/interpreter",
)
OSM_PLACE_TYPES = "suburb|neighbourhood|quarter"

# Capitais SEM bairros oficiais no IBGE, mas com outra divisão intramunicipal reconhecida pela população:
#  - São Paulo: a prefeitura não define bairros por lei; a divisão oficial são os 96 distritos (Pinheiros, Moema...)
#  - Brasília: as 34 Regiões Administrativas vêm como subdistritos (Taguatinga, Sobradinho...)
# (Goiânia só tem "U.T.P." de planejamento; Palmas, Rio Branco e São Luís não têm nada abaixo do município.)
INTRAMUNICIPAL_FALLBACK: dict[str, tuple[str, str]] = {
    "sao-paulo-sp": ("distritos", "NM_DIST"),
    "brasilia-df": ("subdistritos", "NM_SUBDIST"),
}

# Códigos oficiais IBGE (7 dígitos) das 27 capitais + Maringá
CITY_IBGE_CODES: dict[str, str] = {
    "aracaju-se": "2800308",
    "belem-pa": "1501402",
    "belo-horizonte-mg": "3106200",
    "boa-vista-rr": "1400100",
    "brasilia-df": "5300108",
    "campo-grande-ms": "5002704",
    "cuiaba-mt": "5103403",
    "curitiba-pr": "4106902",
    "florianopolis-sc": "4205407",
    "fortaleza-ce": "2304400",
    "goiania-go": "5208707",
    "joao-pessoa-pb": "2507507",
    "macapa-ap": "1600303",
    "maceio-al": "2704302",
    "manaus-am": "1302603",
    "maringa-pr": "4115200",
    "natal-rn": "2408102",
    "palmas-to": "1721000",
    "porto-alegre-rs": "4314902",
    "porto-velho-ro": "1100205",
    "recife-pe": "2611606",
    "rio-branco-ac": "1200401",
    "rio-de-janeiro-rj": "3304557",
    "salvador-ba": "2927408",
    "sao-luis-ma": "2111300",
    "sao-paulo-sp": "3550308",
    "teresina-pi": "2211001",
    "vitoria-es": "3205309",
}


def download_file(url: str, dest: Path) -> Path:
    if dest.exists() and dest.stat().st_size > 10_000:
        return dest
    print(f"Baixando {url} ...")
    req = urllib.request.Request(url, headers={"User-Agent": DEFAULT_USER_AGENT})
    tmp = dest.with_suffix(dest.suffix + ".part")
    with urllib.request.urlopen(req, timeout=120) as resp, tmp.open("wb") as out:
        while True:
            chunk = resp.read(256 * 1024)
            if not chunk:
                break
            out.write(chunk)
    os.replace(tmp, dest)
    print(f"Download concluído: {dest.name} ({dest.stat().st_size / (1024 * 1024):.1f} MB)")
    return dest


def _wkb_ring_bbox(buf: bytes, offset: int, endian: str) -> tuple[float, float, float, float, int]:
    (num_pts,) = struct.unpack_from(f"{endian}I", buf, offset)
    offset += 4
    min_x = min_y = float("inf")
    max_x = max_y = float("-inf")
    for _ in range(num_pts):
        x, y = struct.unpack_from(f"{endian}dd", buf, offset)
        offset += 16
        if x < min_x:
            min_x = x
        if x > max_x:
            max_x = x
        if y < min_y:
            min_y = y
        if y > max_y:
            max_y = y
    return min_x, max_x, min_y, max_y, offset


def _wkb_geom_bbox(buf: bytes, offset: int) -> tuple[float, float, float, float, int] | None:
    if offset + 5 > len(buf):
        return None
    byte_order = buf[offset]
    endian = "<" if byte_order == 1 else ">"
    (gtype_raw,) = struct.unpack_from(f"{endian}I", buf, offset + 1)
    gtype = gtype_raw & 0xFF
    offset += 5

    if gtype == 1:  # Point
        x, y = struct.unpack_from(f"{endian}dd", buf, offset)
        return x, x, y, y, offset + 16
    if gtype == 3:  # Polygon
        (num_rings,) = struct.unpack_from(f"{endian}I", buf, offset)
        offset += 4
        min_x = min_y = float("inf")
        max_x = max_y = float("-inf")
        for _ in range(num_rings):
            rx0, rx1, ry0, ry1, offset = _wkb_ring_bbox(buf, offset, endian)
            min_x, max_x = min(min_x, rx0), max(max_x, rx1)
            min_y, max_y = min(min_y, ry0), max(max_y, ry1)
        return min_x, max_x, min_y, max_y, offset
    if gtype in (4, 5, 6, 7):  # Multi* / Collection
        (num_geoms,) = struct.unpack_from(f"{endian}I", buf, offset)
        offset += 4
        min_x = min_y = float("inf")
        max_x = max_y = float("-inf")
        for _ in range(num_geoms):
            sub = _wkb_geom_bbox(buf, offset)
            if sub is None:
                break
            sx0, sx1, sy0, sy1, offset = sub
            min_x, max_x = min(min_x, sx0), max(max_x, sx1)
            min_y, max_y = min(min_y, sy0), max(max_y, sy1)
        return min_x, max_x, min_y, max_y, offset
    return None


def _point_segment_dist_sq(p: tuple[float, float], a: tuple[float, float], b: tuple[float, float]) -> float:
    ax, ay = a
    bx, by = b
    px, py = p
    dx = bx - ax
    dy = by - ay
    if dx == 0.0 and dy == 0.0:
        return (px - ax) ** 2 + (py - ay) ** 2
    t = ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy)
    t = 0.0 if t < 0.0 else (1.0 if t > 1.0 else t)
    cx = ax + t * dx
    cy = ay + t * dy
    return (px - cx) ** 2 + (py - cy) ** 2


def simplify_ring(pts: list[tuple[float, float]], tolerance: float = 0.00022) -> list[list[float]]:
    """Simplifica um anel fechado (Douglas-Peucker iterativo) para GeoJSON compacto em 4 casas decimais."""
    if len(pts) < 4:
        return []
    closed = pts[0] == pts[-1]
    work = pts[:-1] if closed else list(pts)
    if len(work) < 3:
        return []

    tol_sq = tolerance * tolerance
    keep = [False] * len(work)
    keep[0] = True
    keep[-1] = True
    stack: list[tuple[int, int]] = [(0, len(work) - 1)]

    while stack:
        i0, i1 = stack.pop()
        if i1 <= i0 + 1:
            continue
        max_d = -1.0
        max_idx = -1
        a, b = work[i0], work[i1]
        for idx in range(i0 + 1, i1):
            d = _point_segment_dist_sq(work[idx], a, b)
            if d > max_d:
                max_d = d
                max_idx = idx
        if max_d > tol_sq and max_idx != -1:
            keep[max_idx] = True
            stack.append((i0, max_idx))
            stack.append((max_idx, i1))

    simplified: list[list[float]] = []
    for idx, flag in enumerate(keep):
        if flag:
            rx = round(work[idx][0], 4)
            ry = round(work[idx][1], 4)
            if not simplified or simplified[-1][0] != rx or simplified[-1][1] != ry:
                simplified.append([rx, ry])

    if len(simplified) < 3:
        return []
    if simplified[0] != simplified[-1]:
        simplified.append(simplified[0])
    return simplified


def _wkb_coord_stride(gtype_raw: int) -> int:
    """Retorna o tamanho em bytes de cada vértice WKB (suporta 2D, Z, M, ZM ISO e EWKB)."""
    has_z = bool(gtype_raw & 0x80000000) or (1000 <= (gtype_raw % 4000) < 2000) or (3000 <= (gtype_raw % 4000) < 4000)
    has_m = bool(gtype_raw & 0x40000000) or (2000 <= (gtype_raw % 4000) < 4000)
    dims = 2 + (1 if has_z else 0) + (1 if has_m else 0)
    return dims * 8


def _wkb_read_ring(buf: bytes, offset: int, endian: str, stride: int) -> tuple[list[tuple[float, float]], int]:
    (num_pts,) = struct.unpack_from(f"{endian}I", buf, offset)
    offset += 4
    pts: list[tuple[float, float]] = []
    for _ in range(num_pts):
        x, y = struct.unpack_from(f"{endian}dd", buf, offset)
        offset += stride
        pts.append((x, y))
    return pts, offset


def _wkb_extract_outer_rings(buf: bytes, offset: int) -> tuple[list[list[tuple[float, float]]], int]:
    if offset + 5 > len(buf):
        return [], offset
    byte_order = buf[offset]
    endian = "<" if byte_order == 1 else ">"
    (gtype_raw,) = struct.unpack_from(f"{endian}I", buf, offset + 1)
    has_srid = bool(gtype_raw & 0x20000000)
    base_type = (gtype_raw & 0x0FFFFFFF) % 1000
    stride = _wkb_coord_stride(gtype_raw)
    offset += 5 + (4 if has_srid else 0)

    if base_type == 3:  # Polygon
        (num_rings,) = struct.unpack_from(f"{endian}I", buf, offset)
        offset += 4
        rings: list[list[tuple[float, float]]] = []
        for r_idx in range(num_rings):
            pts, offset = _wkb_read_ring(buf, offset, endian, stride)
            if r_idx == 0 and len(pts) >= 4:
                rings.append(pts)
        return rings, offset

    if base_type in (6, 7):  # MultiPolygon / GeometryCollection
        (num_geoms,) = struct.unpack_from(f"{endian}I", buf, offset)
        offset += 4
        all_rings: list[list[tuple[float, float]]] = []
        for _ in range(num_geoms):
            sub_rings, offset = _wkb_extract_outer_rings(buf, offset)
            all_rings.extend(sub_rings)
        return all_rings, offset

    return [], offset


def gpkg_geom_polygon(blob: bytes | None, tolerance: float = 0.00022) -> dict[str, Any] | None:
    """Extrai GeoJSON simplificado (Polygon ou MultiPolygon) do blob binário GeoPackage."""
    if not blob or len(blob) < 16 or blob[:2] != b"GP":
        return None
    flags = blob[3]
    env_type = (flags >> 1) & 0x07
    env_sizes = {0: 0, 1: 32, 2: 48, 3: 48, 4: 64}
    env_size = env_sizes.get(env_type, 0)
    wkb_offset = 8 + env_size

    try:
        raw_rings, _ = _wkb_extract_outer_rings(blob, wkb_offset)
    except Exception:
        return None

    simplified_rings = [simplify_ring(r, tolerance=tolerance) for r in raw_rings]
    simplified_rings = [r for r in simplified_rings if len(r) >= 4]
    if not simplified_rings:
        return None

    # Limita a no máximo 4 polígonos principais (evita micro-ilhas desnecessárias)
    if len(simplified_rings) > 4:
        simplified_rings.sort(key=len, reverse=True)
        simplified_rings = simplified_rings[:4]

    if len(simplified_rings) == 1:
        return {"type": "Polygon", "coordinates": [simplified_rings[0]]}
    return {"type": "MultiPolygon", "coordinates": [[r] for r in simplified_rings]}


def gpkg_geom_centroid(blob: bytes | None) -> tuple[float, float] | None:
    """Extrai (lat, lng) do cabeçalho binário GeoPackage (envelope ou fallback WKB)."""
    if not blob or len(blob) < 16 or blob[:2] != b"GP":
        return None
    flags = blob[3]
    endian = "<" if (flags & 0x01) else ">"
    env_type = (flags >> 1) & 0x07
    env_sizes = {0: 0, 1: 32, 2: 48, 3: 48, 4: 64}
    env_size = env_sizes.get(env_type, 0)

    if env_type in (1, 2, 3, 4) and len(blob) >= 8 + 32:
        min_x, max_x, min_y, max_y = struct.unpack_from(f"{endian}dddd", blob, 8)
    else:
        res = _wkb_geom_bbox(blob, 8 + env_size)
        if not res:
            return None
        min_x, max_x, min_y, max_y, _ = res

    lng = (min_x + max_x) / 2.0
    lat = (min_y + max_y) / 2.0
    # Valida coordenadas dentro do território brasileiro
    if not (-35.0 <= lat <= 6.0 and -75.0 <= lng <= -32.0):
        return None
    return round(lat, 6), round(lng, 6)


def _merge_polygons(a: dict[str, Any], b: dict[str, Any]) -> dict[str, Any]:
    parts: list[Any] = []
    for g in (a, b):
        if g.get("type") == "Polygon":
            parts.append(g["coordinates"])
        elif g.get("type") == "MultiPolygon":
            parts.extend(g["coordinates"])
    return {"type": "MultiPolygon", "coordinates": parts}


def overpass_query(query: str) -> dict[str, Any]:
    last_exc: Exception | None = None
    for attempt in range(3):
        if attempt:
            time.sleep(20 * attempt)  # 504/429 do Overpass costuma passar em segundos
        for endpoint in OVERPASS_ENDPOINTS:
            req = urllib.request.Request(
                endpoint,
                data=urllib.parse.urlencode({"data": query}).encode("utf-8"),
                headers={"User-Agent": DEFAULT_USER_AGENT},
            )
            try:
                with urllib.request.urlopen(req, timeout=240) as resp:
                    return json.loads(resp.read().decode("utf-8"))
            except Exception as exc:  # servidor fora, certificado vencido, timeout: tenta o próximo
                print(f"[WARN] Overpass {endpoint}: {exc}")
                last_exc = exc
    raise RuntimeError(f"Nenhum servidor Overpass respondeu: {last_exc}")


def _osm_coords(geometry: list[dict[str, float]] | None) -> list[tuple[float, float]]:
    return [(float(g["lon"]), float(g["lat"])) for g in (geometry or []) if "lat" in g and "lon" in g]


def stitch_rings(segments: list[list[tuple[float, float]]]) -> list[list[tuple[float, float]]]:
    """Junta as vias de uma relação OSM (pedaços do contorno, em qualquer ordem e sentido) em anéis fechados."""
    pending = [list(seg) for seg in segments if len(seg) >= 2]
    rings: list[list[tuple[float, float]]] = []
    while pending:
        ring = pending.pop(0)
        while ring[0] != ring[-1]:
            for i, seg in enumerate(pending):
                if seg[0] == ring[-1]:
                    ring.extend(seg[1:])
                elif seg[-1] == ring[-1]:
                    ring.extend(reversed(seg[:-1]))
                elif seg[-1] == ring[0]:
                    ring[:0] = seg[:-1]
                elif seg[0] == ring[0]:
                    ring[:0] = list(reversed(seg[1:]))
                else:
                    continue
                pending.pop(i)
                break
            else:
                break  # contorno incompleto no OSM: descarta este anel
        if len(ring) >= 4 and ring[0] == ring[-1]:
            rings.append(ring)
    return rings


def _osm_element_rings(el: dict[str, Any]) -> list[list[tuple[float, float]]]:
    if el.get("type") == "way":
        return stitch_rings([_osm_coords(el.get("geometry"))])
    outer = [
        _osm_coords(m.get("geometry"))
        for m in el.get("members") or []
        if m.get("type") == "way" and m.get("role") in ("outer", "")
    ]
    return stitch_rings(outer)


def _ring_contains(lng: float, lat: float, ring: list[tuple[float, float]]) -> bool:
    inside = False
    j = len(ring) - 1
    for i in range(len(ring)):
        xi, yi = ring[i]
        xj, yj = ring[j]
        if (yi > lat) != (yj > lat) and lng < (xj - xi) * (lat - yi) / ((yj - yi) or 1e-12) + xi:
            inside = not inside
        j = i
    return inside


def _rings_centroid(rings: list[list[tuple[float, float]]]) -> tuple[float, float]:
    """Centro do envelope do maior anel (mesmo critério do IBGE): (lat, lng)."""
    ring = max(rings, key=len)
    xs = [p[0] for p in ring]
    ys = [p[1] for p in ring]
    return round((min(ys) + max(ys)) / 2.0, 6), round((min(xs) + max(xs)) / 2.0, 6)


# ==================== CNEFE 2022 GAP-FILLING (HULL-BOUNDED VORONOI) ====================
_CNEFE_SKIP_RE = re.compile(
    r"\b(rural|zona rural|area rural|estrada|rodovia|gleba|fazenda|sitio|chacara rural|distrito sede|"
    r"zona urbana|area urbana|loteamento rural|br\s*\d|pr\s*\d|sp\s*\d|ms\s*\d|mg\s*\d|rj\s*\d|rs\s*\d|sc\s*\d)\b",
    re.IGNORECASE,
)
_PT_LOWER_WORDS = {"da", "de", "do", "das", "dos", "e", "em", "na", "no", "nas", "nos", "a", "o"}
_ROMAN_WORDS = {"ii": "II", "iii": "III", "iv": "IV", "v": "V", "vi": "VI", "vii": "VII", "viii": "VIII"}


def _canon_cnefe_key(norm: str) -> str:
    clean = re.sub(r"[-–—/]+", " ", str(norm or "")).strip()
    clean = re.sub(r"\s+", " ", clean)
    return re.sub(r"\b0+(\d)", r"\1", clean)


def _format_pt_bairro_name(raw: str) -> str:
    words = re.sub(r"\s+", " ", str(raw or "")).strip().split(" ")
    out: list[str] = []
    for idx, w in enumerate(words):
        lw = w.lower()
        if lw in _ROMAN_WORDS:
            out.append(_ROMAN_WORDS[lw])
        elif idx > 0 and lw in _PT_LOWER_WORDS:
            out.append(lw)
        elif w.isdigit():
            out.append(w)
        else:
            out.append(w[:1].upper() + w[1:].lower())
    return " ".join(out)


def _point_in_geojson_poly(lng: float, lat: float, geom: dict[str, Any] | None) -> bool:
    if not geom:
        return False
    gtype = geom.get("type")
    if gtype == "Polygon":
        ring = (geom.get("coordinates") or [[]])[0]
        return len(ring) >= 4 and _ring_contains(lng, lat, [(p[0], p[1]) for p in ring])
    if gtype == "MultiPolygon":
        for poly in geom.get("coordinates") or []:
            ring = (poly or [[]])[0]
            if len(ring) >= 4 and _ring_contains(lng, lat, [(p[0], p[1]) for p in ring]):
                return True
    return False


def _convex_hull(pts: list[tuple[float, float]]) -> list[tuple[float, float]]:
    """Andrew's monotone chain convex hull em ordem anti-horária (sem fechar o anel)."""
    uniq = sorted(set(pts))
    if len(uniq) <= 2:
        return uniq

    def cross(o: tuple[float, float], a: tuple[float, float], b: tuple[float, float]) -> float:
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])

    lower: list[tuple[float, float]] = []
    for p in uniq:
        while len(lower) >= 2 and cross(lower[-2], lower[-1], p) <= 0:
            lower.pop()
        lower.append(p)
    upper: list[tuple[float, float]] = []
    for p in reversed(uniq):
        while len(upper) >= 2 and cross(upper[-2], upper[-1], p) <= 0:
            upper.pop()
        upper.append(p)
    return lower[:-1] + upper[:-1]


def _buffer_convex_poly(
    hull: list[tuple[float, float]], center: tuple[float, float], pad_deg: float = 0.0011
) -> list[tuple[float, float]]:
    """Expande suavemente um polígono convexo (ou cria um octógono se houver < 3 pontos) para cobrir ruas da borda."""
    cx, cy = center
    if len(hull) < 3:
        r = max(pad_deg * 2.0, 0.0022)
        return [(cx + r * math.cos(2 * math.pi * i / 8), cy + r * math.sin(2 * math.pi * i / 8)) for i in range(8)]
    expanded: list[tuple[float, float]] = []
    for x, y in hull:
        dx, dy = x - cx, y - cy
        d = math.hypot(dx, dy)
        if d > 1e-7:
            expanded.append((x + (dx / d) * pad_deg, y + (dy / d) * pad_deg))
        else:
            expanded.append((x, y))
    return expanded


def _clip_polygon_halfplane(
    poly: list[tuple[float, float]],
    px: float,
    py: float,
    nx: float,
    ny: float,
) -> list[tuple[float, float]]:
    """Sutherland-Hodgman: mantém a metade do polígono onde (v - p) · n <= 0."""
    if len(poly) < 3:
        return []
    out: list[tuple[float, float]] = []
    prev = poly[-1]
    prev_d = (prev[0] - px) * nx + (prev[1] - py) * ny
    for cur in poly:
        cur_d = (cur[0] - px) * nx + (cur[1] - py) * ny
        if cur_d <= 0:
            if prev_d > 0:
                t = prev_d / (prev_d - cur_d)
                out.append((prev[0] + t * (cur[0] - prev[0]), prev[1] + t * (cur[1] - prev[1])))
            out.append(cur)
        elif prev_d <= 0:
            t = prev_d / (prev_d - cur_d)
            out.append((prev[0] + t * (cur[0] - prev[0]), prev[1] + t * (cur[1] - prev[1])))
        prev, prev_d = cur, cur_d
    return out


def _poly_area_deg2(poly: list[tuple[float, float]]) -> float:
    if len(poly) < 3:
        return 0.0
    acc = 0.0
    n = len(poly)
    for i in range(n):
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % n]
        acc += x1 * y2 - x2 * y1
    return abs(acc) * 0.5


def build_cnefe_gap_polygons(
    slug: str,
    city_name: str,
    existing_rows: list[dict[str, Any]],
    *,
    force: bool = False,
    min_addresses: int = 40,
    min_street_pts: int = 3,
) -> list[dict[str, Any]]:
    """Complementa lacunas do IBGE (ex.: Maringá 40.5%, Porto Velho 57.6%, cidades sem malha) usando ruas reais do CNEFE 2022.

    Cada bairro faltante ganha um polígono limpo (envoltória das ruas com filtro de outliers + recorte de Voronoi
    pelos vizinhos para formar fronteiras contínuas sem sobreposição). Só entra quando a cobertura atual é < 90%
    (ou quando `force=True`).
    """
    cnefe_path = ROOT_DIR / "data_cache" / "cnefe" / f"{slug}.json.gz"
    if not cnefe_path.exists():
        return []
    try:
        data = json.load(gzip.open(cnefe_path, "rt", encoding="utf-8"))
    except Exception:
        return []

    locs = data.get("localidades") or {}
    ruas = data.get("ruas") or {}
    if not locs:
        return []

    existing_polys = [r.get("polygon_json") for r in existing_rows if r.get("polygon_json")]
    existing_keys = {_canon_cnefe_key(r.get("nome_normalizado", "")) for r in existing_rows}
    existing_sites = [
        (float(r["lng"]), float(r["lat"]), 0.0045)
        for r in existing_rows
        if r.get("polygon_json") and r.get("lat") is not None and r.get("lng") is not None
    ]

    # Mede cobertura atual da malha existente sobre os endereços do CNEFE
    total_addr = sum(int(v[3]) for v in locs.values() if len(v) >= 4)
    covered_addr = 0
    if existing_polys and total_addr > 0:
        for v in locs.values():
            if len(v) >= 4:
                lng, lat = float(v[2]), float(v[1])
                if any(_point_in_geojson_poly(lng, lat, p) for p in existing_polys):
                    covered_addr += int(v[3])
    cov_ratio = (covered_addr / total_addr) if total_addr > 0 else 1.0
    if not force and existing_polys and cov_ratio >= 0.90:
        return []

    city_norm = _canon_cnefe_key(normalize_text(city_name))
    merged: dict[str, dict[str, Any]] = {}
    for raw_k, v in locs.items():
        if not isinstance(v, list) or len(v) < 4:
            continue
        disp, lat, lng, n = str(v[0]), float(v[1]), float(v[2]), int(v[3])
        ck = _canon_cnefe_key(normalize_text(raw_k))
        if not ck or len(ck) < 3 or ck.isdigit() or ck == city_norm or ck in ("sede", "centro urbano"):
            continue
        if _CNEFE_SKIP_RE.search(ck):
            continue
        m = merged.setdefault(ck, {"disp": disp, "best_n": -1, "n": 0, "pts": [], "raw_keys": set()})
        m["n"] += n
        m["raw_keys"].add(normalize_text(raw_k))
        if n > m["best_n"]:
            m["best_n"] = n
            m["disp"] = disp
        m["pts"].append((lng, lat))

    for r in ruas.values():
        if not isinstance(r, list) or len(r) < 5:
            continue
        loc_info = r[4]
        if isinstance(loc_info, str):
            ck = _canon_cnefe_key(normalize_text(loc_info))
            if ck in merged:
                merged[ck]["pts"].append((float(r[2]), float(r[1])))
        elif isinstance(loc_info, dict):
            for lk, lv in loc_info.items():
                ck = _canon_cnefe_key(normalize_text(lk))
                if ck in merged and isinstance(lv, list) and len(lv) >= 2:
                    merged[ck]["pts"].append((float(lv[1]), float(lv[0])))

    # Seleciona localidades relevantes que NÃO estão cobertas pela malha IBGE/OSM existente
    candidates: list[dict[str, Any]] = []
    for ck, m in merged.items():
        if m["n"] < min_addresses or len(m["pts"]) < min_street_pts:
            continue
        if ck in existing_keys:
            continue
        xs = sorted(p[0] for p in m["pts"])
        ys = sorted(p[1] for p in m["pts"])
        med_x, med_y = xs[len(xs) // 2], ys[len(ys) // 2]

        # Se o centróide já cai dentro de um polígono oficial IBGE, não duplicar por cima
        if existing_polys and any(_point_in_geojson_poly(med_x, med_y, p) for p in existing_polys):
            continue

        # Remove outliers de endereços etiquetados errado no CNEFE
        dists = sorted(math.hypot(p[0] - med_x, p[1] - med_y) for p in m["pts"])
        med_d = dists[len(dists) // 2]
        max_d = max(0.011, min(0.035, med_d * 2.35))
        clean_pts = [p for p in m["pts"] if math.hypot(p[0] - med_x, p[1] - med_y) <= max_d]
        if len(clean_pts) < 3:
            clean_pts = m["pts"]

        cx = sum(p[0] for p in clean_pts) / len(clean_pts)
        cy = sum(p[1] for p in clean_pts) / len(clean_pts)
        char_r = max(0.0025, min(0.018, sum(math.hypot(p[0] - cx, p[1] - cy) for p in clean_pts) / len(clean_pts)))
        hull = _convex_hull(clean_pts)
        base_poly = _buffer_convex_poly(hull, (cx, cy), pad_deg=0.0012)
        aliases = sorted(k for k in m["raw_keys"] if k != ck)

        candidates.append(
            {
                "ck": ck,
                "disp": _format_pt_bairro_name(m["disp"]),
                "n": m["n"],
                "cx": cx,
                "cy": cy,
                "char_r": char_r,
                "base_poly": base_poly,
                "aliases": aliases,
            }
        )

    if not candidates:
        return []

    # Recorte de Voronoi ponderado pelos vizinhos (CNEFE + IBGE) para eliminar sobreposições
    all_sites = [(c["cx"], c["cy"], c["char_r"], c["ck"]) for c in candidates] + [
        (sx, sy, sr, f"__ibge_{idx}") for idx, (sx, sy, sr) in enumerate(existing_sites)
    ]

    out_rows: list[dict[str, Any]] = []
    for c in candidates:
        poly = list(c["base_poly"])
        cx, cy, r_self, ck = c["cx"], c["cy"], c["char_r"], c["ck"]
        for ox, oy, r_other, ock in all_sites:
            if ock == ck:
                continue
            dx, dy = ox - cx, oy - cy
            dist = math.hypot(dx, dy)
            if dist < 1e-6 or dist > 0.065:
                continue
            weight = r_self / (r_self + r_other)
            weight = max(0.36, min(0.64, weight))
            mx = cx + dx * weight
            my = cy + dy * weight
            clipped = _clip_polygon_halfplane(poly, mx, my, dx, dy)
            if len(clipped) >= 3 and _poly_area_deg2(clipped) > 1e-8:
                poly = clipped

        if len(poly) < 3:
            continue
        ring_closed = poly + [poly[0]]
        simplified = simplify_ring(ring_closed, tolerance=0.00018)
        if len(simplified) < 4:
            simplified = [[round(x, 4), round(y, 4)] for x, y in ring_closed]
        if len(simplified) < 4:
            continue
        if simplified[0] != simplified[-1]:
            simplified.append(simplified[0])

        # Centróide visual do polígono recortado (para o rótulo cair dentro da área desenhada)
        p_xs = [pt[0] for pt in simplified[:-1]]
        p_ys = [pt[1] for pt in simplified[:-1]]
        label_lng = round(sum(p_xs) / len(p_xs), 6)
        label_lat = round(sum(p_ys) / len(p_ys), 6)
        if not (-35.0 <= label_lat <= 6.0 and -75.0 <= label_lng <= -32.0):
            continue

        out_rows.append(
            {
                "city_slug": slug,
                "nome_normalizado": ck,
                "nome_exibicao": c["disp"][:120],
                "lat": label_lat,
                "lng": label_lng,
                "aliases": c["aliases"],
                "fonte": "cnefe_hull",
                "polygon_json": {"type": "Polygon", "coordinates": [simplified]},
            }
        )

    return out_rows


def fetch_osm_neighbourhoods(slug: str, ibge_code: str, tolerance: float = 0.00022) -> list[dict[str, Any]]:
    """Bairros do OSM: contornos admin_level=10 quando existem; senão, pontos place=suburb/neighbourhood/quarter."""
    data = overpass_query(
        f"""[out:json][timeout:200];
area["boundary"="administrative"]["IBGE:GEOCODIGO"="{ibge_code}"]->.a;
relation["boundary"="administrative"]["IBGE:GEOCODIGO"="{ibge_code}"];
out geom;
(relation["boundary"="administrative"]["admin_level"="10"](area.a);
 way["boundary"="administrative"]["admin_level"="10"](area.a););
out geom;
node["place"~"^({OSM_PLACE_TYPES})$"](area.a);
out;"""
    )
    elements = data.get("elements") or []
    municipio = [e for e in elements if (e.get("tags") or {}).get("IBGE:GEOCODIGO") == ibge_code]
    municipio_rings = _osm_element_rings(municipio[0]) if municipio else []

    bucket: dict[str, dict[str, Any]] = {}
    for el in elements:
        tags = el.get("tags") or {}
        if el.get("type") == "node" or tags.get("admin_level") != "10":
            continue
        name = str(tags.get("name") or "").strip()
        norm = normalize_text(name)
        rings = _osm_element_rings(el)
        if not norm or len(norm) < 2 or norm.isdigit() or not rings:
            continue
        lat, lng = _rings_centroid(rings)
        # A busca por área também traz bairros de cidades vizinhas que só encostam na divisa
        if municipio_rings and not any(_ring_contains(lng, lat, r) for r in municipio_rings):
            continue
        simplified = [r for r in (simplify_ring(r, tolerance=tolerance) for r in rings) if len(r) >= 4]
        if not simplified:
            continue
        simplified.sort(key=len, reverse=True)
        simplified = simplified[:4]
        poly = (
            {"type": "Polygon", "coordinates": [simplified[0]]}
            if len(simplified) == 1
            else {"type": "MultiPolygon", "coordinates": [[r] for r in simplified]}
        )
        if norm in bucket:
            bucket[norm]["polygon_json"] = _merge_polygons(bucket[norm]["polygon_json"], poly)
            continue
        bucket[norm] = {
            "city_slug": slug,
            "nome_normalizado": norm,
            "nome_exibicao": name[:120],
            "lat": lat,
            "lng": lng,
            "aliases": [],
            "fonte": "osm_admin10",
            "polygon_json": poly,
        }

    if len(bucket) >= 5:
        return list(bucket.values())

    # Sem contornos: só os pontos dos bairros (o mapa desenha círculos, mas as notícias ganham bairro)
    points: dict[str, dict[str, Any]] = {}
    for el in elements:
        if el.get("type") != "node" or "lat" not in el:
            continue
        name = str((el.get("tags") or {}).get("name") or "").strip()
        norm = normalize_text(name)
        if not norm or len(norm) < 2 or norm.isdigit() or norm in points:
            continue
        points[norm] = {
            "city_slug": slug,
            "nome_normalizado": norm,
            "nome_exibicao": name[:120],
            "lat": round(float(el["lat"]), 6),
            "lng": round(float(el["lon"]), 6),
            "aliases": [],
            "fonte": "osm_place",
            "polygon_json": None,
        }
    return list(points.values())


def read_ibge_gpkg(
    gpkg_path: Path,
    cd_mun_to_slug: dict[str, str],
    fonte_label: str,
    include_polygons: bool = True,
    name_column: str = "",
) -> dict[str, list[dict[str, Any]]]:
    conn = sqlite3.connect(str(gpkg_path))
    try:
        cur = conn.cursor()
        row = cur.execute("SELECT table_name, column_name FROM gpkg_geometry_columns LIMIT 1").fetchone()
        if not row:
            raise RuntimeError(f"GeoPackage inválido (sem gpkg_geometry_columns): {gpkg_path}")
        table_name, geom_col = row

        cols = [r[1] for r in cur.execute(f'PRAGMA table_info("{table_name}")').fetchall()]
        col_upper = {c.upper(): c for c in cols}

        cd_mun_col = col_upper.get("CD_MUN")
        name_col = (
            (col_upper.get(name_column.upper()) if name_column else None)
            or col_upper.get("NM_BAIRRO")
            or col_upper.get("NM_SUBDIST")
            or col_upper.get("NM_DIST")
            or col_upper.get("NOME")
        )
        if not cd_mun_col or not name_col:
            raise RuntimeError(f"Colunas esperadas não encontradas em {table_name}: {cols}")

        placeholders = ",".join("?" for _ in cd_mun_to_slug)
        sql = f'SELECT "{cd_mun_col}", "{name_col}", "{geom_col}" FROM "{table_name}" WHERE "{cd_mun_col}" IN ({placeholders})'
        params = list(cd_mun_to_slug.keys())

        results: dict[str, dict[str, dict[str, Any]]] = {}
        for cd_mun, raw_name, blob in cur.execute(sql, params):
            slug = cd_mun_to_slug.get(str(cd_mun).strip())
            if not slug:
                continue
            name = str(raw_name or "").strip()
            norm = normalize_text(name)
            if not norm or len(norm) < 2 or norm.isdigit():  # 2 letras: distrito da Sé (SP)
                continue
            centroid = gpkg_geom_centroid(blob)
            if not centroid:
                continue
            lat, lng = centroid
            poly = gpkg_geom_polygon(blob) if include_polygons else None
            bucket = results.setdefault(slug, {})
            if norm not in bucket:
                entry: dict[str, Any] = {
                    "city_slug": slug,
                    "nome_normalizado": norm,
                    "nome_exibicao": name[:120],
                    "lat": lat,
                    "lng": lng,
                    "aliases": [],
                    "fonte": fonte_label,
                }
                if include_polygons:
                    entry["polygon_json"] = poly
                bucket[norm] = entry
            elif include_polygons and poly and bucket[norm].get("polygon_json"):
                # Mesma unidade em mais de um pedaço (ex.: Park Way-DF): junta tudo num MultiPolygon
                bucket[norm]["polygon_json"] = _merge_polygons(bucket[norm]["polygon_json"], poly)
        return {slug: list(items.values()) for slug, items in results.items()}
    finally:
        conn.close()


def regeocode_city_level_occurrences(sb: SupabaseClient, dry_run: bool = False) -> int:
    """Atualiza ocorrências com precisao='cidade' que agora casam com um bairro em public.neighborhoods."""
    rows = sb.get_all(
        "/rest/v1/occurrences?select=id,city_slug,titulo,resumo,bairro,endereco&precisao=eq.cidade&city_slug=not.is.null",
        order="id",
    )
    if not rows:
        print("Re-geocodificação: nenhuma ocorrência com precisao='cidade' encontrada.")
        return 0

    by_city: dict[str, list[dict[str, Any]]] = {}
    for r in rows:
        by_city.setdefault(r["city_slug"], []).append(r)

    upgraded = 0
    for city_slug, occs in by_city.items():
        q = urllib.parse.quote(city_slug)
        nb_rows = (
            sb.get(
                f"/rest/v1/neighborhoods?select=nome_normalizado,nome_exibicao,lat,lng,aliases&city_slug=eq.{q}&limit=2000"
            )
            or []
        )
        if not nb_rows:
            continue

        entries: list[tuple[str, str, float, float]] = []
        for b in nb_rows:
            norm = normalize_text(b.get("nome_normalizado", ""))
            disp = str(b.get("nome_exibicao") or norm).strip()
            if len(norm) >= 4:
                entries.append((norm, disp, float(b["lat"]), float(b["lng"])))
                for a in b.get("aliases") or []:
                    an = normalize_text(a)
                    if len(an) >= 4 and an != norm:
                        entries.append((an, disp, float(b["lat"]), float(b["lng"])))
        entries.sort(key=lambda x: len(x[0]), reverse=True)

        for occ in occs:
            raw_pool = " ".join(str(occ.get(k) or "") for k in ("bairro", "endereco", "titulo", "resumo"))
            pool = f" {normalize_text(raw_pool)} "
            matched = None
            for norm_name, disp_name, b_lat, b_lng in entries:
                if f" {norm_name} " in pool:
                    matched = (disp_name, b_lat, b_lng)
                    break
            if not matched:
                continue
            disp_name, b_lat, b_lng = matched
            jlat, jlng = deterministic_jitter(occ["id"], radius_deg=0.004)
            upgraded += 1
            if not dry_run:
                sb.patch(
                    f"/rest/v1/occurrences?id=eq.{urllib.parse.quote(occ['id'])}",
                    {
                        "bairro": disp_name[:140],
                        "lat": round(b_lat + jlat, 6),
                        "lng": round(b_lng + jlng, 6),
                        "precisao": "bairro",
                        "geo_fonte": "ibge",
                    },
                )

    print(
        f"Re-geocodificação concluída: {upgraded} ocorrências promovidas de 'cidade' para 'bairro'{' (dry-run)' if dry_run else ''}."
    )
    return upgraded


def main() -> int:
    parser = argparse.ArgumentParser(description="Seed oficial de bairros das 27 capitais + Maringá (IBGE Censo 2022).")
    parser.add_argument("--only-city", default="", help="Slug específico de uma cidade.")
    parser.add_argument("--min-existing", type=int, default=30, help="Pula cidades que já possuem >= N bairros.")
    parser.add_argument("--force", action="store_true", help="Insere/mescla mesmo para cidades já populadas.")
    parser.add_argument(
        "--update-polygons", action="store_true", help="Atualiza polygon_json em bairros já existentes no Supabase."
    )
    parser.add_argument(
        "--regeocode-recent", action="store_true", help="Promove pins 'cidade' para 'bairro' após o seed."
    )
    parser.add_argument("--dry-run", action="store_true", help="Não grava no Supabase.")
    parser.add_argument("--sem-osm", action="store_true", help="Não consulta o OpenStreetMap (só malhas do IBGE).")
    parser.add_argument(
        "--sem-cnefe",
        action="store_true",
        help="Não complementa buracos do IBGE com polígonos gerados a partir das ruas do CNEFE 2022.",
    )
    parser.add_argument(
        "--fill-cnefe",
        action="store_true",
        help="Força o complemento com polígonos do CNEFE 2022 mesmo quando a cobertura IBGE já é alta.",
    )
    parser.add_argument(
        "--min-pop",
        type=int,
        default=0,
        help="Além das 28 do catálogo, todos os municípios com população >= N (código IBGE vem de public.cities).",
    )
    args = parser.parse_args()

    dev_vars = load_local_dev_vars()
    sb_url = get_env("SUPABASE_URL", dev_vars)
    sb_key = get_env("SUPABASE_SERVICE_ROLE_KEY", dev_vars)
    if not sb_url or not sb_key:
        print("Erro: defina SUPABASE_URL e SUPABASE_SERVICE_ROLE_KEY.", file=sys.stderr)
        return 1

    sb = SupabaseClient(sb_url, sb_key)
    # Filtra pelos slugs alvo: a tabela cities tem os 5.570 municípios (um limit=100 só trazia cidades com "A")
    slugs_csv = ",".join(sorted(CITY_IBGE_CODES))
    cities = (
        sb.get(
            f"/rest/v1/cities?select=slug,nome,uf,lat,lng,ativa,codigo_ibge&ativa=eq.true&slug=in.({slugs_csv})&order=nome.asc"
        )
        or []
    )
    if args.min_pop:
        known = {c["slug"] for c in cities}
        cities += [
            c
            for c in sb.get_all(
                f"/rest/v1/cities?select=slug,nome,uf,lat,lng,ativa,codigo_ibge&ativa=eq.true&populacao=gte.{int(args.min_pop)}",
                order="slug",
            )
            if c["slug"] not in known and c.get("codigo_ibge")
        ]
    # Código IBGE de 7 dígitos por cidade: catálogo fixo das 28 + coluna codigo_ibge das demais
    codes = {c["slug"]: CITY_IBGE_CODES.get(c["slug"]) or str(c.get("codigo_ibge") or "").strip() for c in cities}
    if args.only_city:
        wanted = args.only_city.strip().lower()
        cities = [c for c in cities if c["slug"] == wanted]
        if not cities:
            print(f"Cidade '{wanted}' não encontrada.", file=sys.stderr)
            return 1

    # Contagem por cidade (uma consulta global seria cortada pelo max-rows do PostgREST, 1000 linhas)
    existing_counts: dict[str, int] = {}
    for c in cities:
        rows = sb.get(f"/rest/v1/neighborhoods?select=id&city_slug=eq.{c['slug']}&limit=5000") or []
        existing_counts[c["slug"]] = len(rows)

    target_cities = []
    for c in cities:
        slug = c["slug"]
        cur_cnt = existing_counts.get(slug, 0)
        if not args.force and not args.update_polygons and not args.fill_cnefe and cur_cnt >= args.min_existing:
            print(f"[SKIP] {slug:20s} | já possui {cur_cnt:3d} bairros")
            continue
        if codes.get(slug):
            target_cities.append(c)

    if not target_cities:
        print("Todas as cidades alvo já possuem bairros suficientes.")
        if args.regeocode_recent:
            regeocode_city_level_occurrences(sb, dry_run=args.dry_run)
        return 0

    cache_dir = Path(tempfile.gettempdir()) / "radarbr_ibge"
    cache_dir.mkdir(parents=True, exist_ok=True)
    bairros_gpkg = download_file(IBGE_BAIRROS_URL, cache_dir / "BR_bairros_CD2022.gpkg")

    cd_map = {codes[c["slug"]]: c["slug"] for c in target_cities}
    by_slug = read_ibge_gpkg(bairros_gpkg, cd_map, fonte_label="ibge_cd2022")

    # Capitais sem bairros oficiais: usa a divisão intramunicipal reconhecida (distritos de SP, RAs do DF)
    for c in target_cities:
        slug = c["slug"]
        if len(by_slug.get(slug, [])) >= 5 or slug not in INTRAMUNICIPAL_FALLBACK:
            continue
        layer, name_column = INTRAMUNICIPAL_FALLBACK[slug]
        uf = c["uf"].upper()
        try:
            gpkg = download_file(
                IBGE_INTRAMUNICIPAL_UF_URL.format(layer=layer, uf=uf), cache_dir / f"{uf}_{layer}_CD2022.gpkg"
            )
            fallback = read_ibge_gpkg(
                gpkg, {codes[slug]: slug}, fonte_label=f"ibge_{layer}_cd2022", name_column=name_column
            )
            if fallback.get(slug):
                by_slug.setdefault(slug, []).extend(fallback[slug])
        except Exception as exc:
            print(f"[WARN] Malha de {layer} ({uf}) indisponível para {slug}: {exc}")

    # Último recurso: OpenStreetMap para capitais sem nada utilizável no IBGE
    # (--sem-osm: as localidades do CNEFE 2022 já completam o dicionário na coleta)
    for c in target_cities:
        slug = c["slug"]
        if args.sem_osm or len(by_slug.get(slug, [])) >= 5:
            continue
        try:
            osm_rows = fetch_osm_neighbourhoods(slug, codes[slug])
            if osm_rows:
                by_slug[slug] = osm_rows
        except Exception as exc:
            print(f"[WARN] OpenStreetMap indisponível para {slug}: {exc}")

    # Complemento CNEFE 2022: preenche buracos de malhas IBGE incompletas (ex.: Maringá, Porto Velho, Cuiabá)
    # e cria polígonos limpos para cidades sem malha IBGE/OSM (ex.: Rio Branco, São Luís, Campinas...)
    if not args.sem_cnefe:
        for c in target_cities:
            slug = c["slug"]
            existing = by_slug.get(slug, [])
            cnefe_rows = build_cnefe_gap_polygons(slug, c["nome"], existing, force=args.fill_cnefe)
            if cnefe_rows:
                by_slug.setdefault(slug, []).extend(cnefe_rows)

    total_sent = 0
    for c in target_cities:
        slug = c["slug"]
        rows = by_slug.get(slug, [])
        if not args.dry_run and rows:
            sb.upsert(
                "neighborhoods",
                "city_slug,nome_normalizado",
                rows,
                batch_size=40,
                ignore_duplicates=not (args.update_polygons or args.fill_cnefe),
            )
        total_sent += len(rows)
        poly_cnt = sum(1 for r in rows if r.get("polygon_json"))
        fontes = ",".join(sorted({r["fonte"] for r in rows})) or "-"
        print(
            f"[OK]   {slug:20s} | {len(rows):3d} bairros ({poly_cnt:3d} polígonos) | fonte {fontes} | tinha {existing_counts.get(slug, 0)}"
        )

    print(f"\nTotal de bairros enviados: {total_sent}{' (dry-run)' if args.dry_run else ''}.")

    if args.regeocode_recent:
        regeocode_city_level_occurrences(sb, dry_run=args.dry_run)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
