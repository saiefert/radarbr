#!/usr/bin/env python3
"""
RadarBR — Seed Oficial de Bairros das 27 Capitais + Maringá (IBGE Censo 2022).

Baixa diretamente o GeoPackage oficial do IBGE (`BR_bairros_CD2022.gpkg`, 53 MB),
lê via `sqlite3` + `struct` da stdlib (zero dependências externas, sem timeout de Overpass),
calcula o centróide geográfico de cada bairro oficial pelo envelope/WKB e popula
`public.neighborhoods` preservando registros existentes (`ignore_duplicates=True`).

Para capitais cuja divisão intramunicipal oficial no IBGE usa subdistritos/RAs
(ex.: Brasília-DF), baixa automaticamente o recorte estadual leve de subdistritos
(`UF_subdistritos_CD2022.gpkg`).

Uso:
  python scripts/seed_neighborhoods_ibge.py --dry-run
  python scripts/seed_neighborhoods_ibge.py --regeocode-recent
  python scripts/seed_neighborhoods_ibge.py --only-city curitiba-pr
"""

from __future__ import annotations

import argparse
import os
import sqlite3
import struct
import sys
import tempfile
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from radarbr_lib import (
    DEFAULT_USER_AGENT,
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
IBGE_SUBDISTRITOS_UF_URL = (
    "https://geoftp.ibge.gov.br/organizacao_do_territorio/malhas_territoriais/"
    "malhas_de_setores_censitarios__divisoes_intramunicipais/censo_2022/subdistritos/gpkg/UF/{uf}_subdistritos_CD2022.gpkg"
)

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


def read_ibge_gpkg(
    gpkg_path: Path,
    cd_mun_to_slug: dict[str, str],
    fonte_label: str,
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
            col_upper.get("NM_BAIRRO")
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
            if not norm or len(norm) < 3 or norm.isdigit():
                continue
            centroid = gpkg_geom_centroid(blob)
            if not centroid:
                continue
            lat, lng = centroid
            bucket = results.setdefault(slug, {})
            if norm not in bucket:
                bucket[norm] = {
                    "city_slug": slug,
                    "nome_normalizado": norm,
                    "nome_exibicao": name[:120],
                    "lat": lat,
                    "lng": lng,
                    "aliases": [],
                    "fonte": fonte_label,
                }
        return {slug: list(items.values()) for slug, items in results.items()}
    finally:
        conn.close()


def regeocode_city_level_occurrences(sb: SupabaseClient, dry_run: bool = False) -> int:
    """Atualiza ocorrências com precisao='cidade' que agora casam com um bairro em public.neighborhoods."""
    rows = sb.get(
        "/rest/v1/occurrences?select=id,city_slug,titulo,resumo,bairro,endereco&precisao=eq.cidade&city_slug=not.is.null&limit=2000"
    ) or []
    if not rows:
        print("Re-geocodificação: nenhuma ocorrência com precisao='cidade' encontrada.")
        return 0

    by_city: dict[str, list[dict[str, Any]]] = {}
    for r in rows:
        by_city.setdefault(r["city_slug"], []).append(r)

    upgraded = 0
    for city_slug, occs in by_city.items():
        q = urllib.parse.quote(city_slug)
        nb_rows = sb.get(
            f"/rest/v1/neighborhoods?select=nome_normalizado,nome_exibicao,lat,lng,aliases&city_slug=eq.{q}&limit=2000"
        ) or []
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
            raw_pool = " ".join(
                str(occ.get(k) or "") for k in ("bairro", "endereco", "titulo", "resumo")
            )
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

    print(f"Re-geocodificação concluída: {upgraded} ocorrências promovidas de 'cidade' para 'bairro'{' (dry-run)' if dry_run else ''}.")
    return upgraded


def main() -> int:
    parser = argparse.ArgumentParser(description="Seed oficial de bairros das 27 capitais + Maringá (IBGE Censo 2022).")
    parser.add_argument("--only-city", default="", help="Slug específico de uma cidade.")
    parser.add_argument("--min-existing", type=int, default=30, help="Pula cidades que já possuem >= N bairros.")
    parser.add_argument("--force", action="store_true", help="Insere/mescla mesmo para cidades já populadas.")
    parser.add_argument("--regeocode-recent", action="store_true", help="Promove pins 'cidade' para 'bairro' após o seed.")
    parser.add_argument("--dry-run", action="store_true", help="Não grava no Supabase.")
    args = parser.parse_args()

    dev_vars = load_local_dev_vars()
    sb_url = get_env("SUPABASE_URL", dev_vars)
    sb_key = get_env("SUPABASE_SERVICE_ROLE_KEY", dev_vars)
    if not sb_url or not sb_key:
        print("Erro: defina SUPABASE_URL e SUPABASE_SERVICE_ROLE_KEY.", file=sys.stderr)
        return 1

    sb = SupabaseClient(sb_url, sb_key)
    cities = sb.get("/rest/v1/cities?select=slug,nome,uf,lat,lng,ativa&ativa=eq.true&order=nome.asc&limit=100") or []
    if args.only_city:
        wanted = args.only_city.strip().lower()
        cities = [c for c in cities if c["slug"] == wanted]
        if not cities:
            print(f"Cidade '{wanted}' não encontrada.", file=sys.stderr)
            return 1

    existing_nb = sb.get("/rest/v1/neighborhoods?select=city_slug&limit=15000") or []
    existing_counts: dict[str, int] = {}
    for row in existing_nb:
        slug = row.get("city_slug")
        if slug:
            existing_counts[slug] = existing_counts.get(slug, 0) + 1

    target_cities = []
    for c in cities:
        slug = c["slug"]
        cur_cnt = existing_counts.get(slug, 0)
        if not args.force and cur_cnt >= args.min_existing:
            print(f"[SKIP] {slug:20s} | já possui {cur_cnt:3d} bairros")
            continue
        if slug in CITY_IBGE_CODES:
            target_cities.append(c)

    if not target_cities:
        print("Todas as cidades alvo já possuem bairros suficientes.")
        if args.regeocode_recent:
            regeocode_city_level_occurrences(sb, dry_run=args.dry_run)
        return 0

    cache_dir = Path(tempfile.gettempdir()) / "radarbr_ibge"
    cache_dir.mkdir(parents=True, exist_ok=True)
    bairros_gpkg = download_file(IBGE_BAIRROS_URL, cache_dir / "BR_bairros_CD2022.gpkg")

    cd_map = {CITY_IBGE_CODES[c["slug"]]: c["slug"] for c in target_cities}
    by_slug = read_ibge_gpkg(bairros_gpkg, cd_map, fonte_label="ibge_cd2022")

    # Fallback para subdistritos/RAs estaduais (ex.: Brasília-DF) quando a capital tem poucos/zero bairros oficiais
    for c in target_cities:
        slug = c["slug"]
        if len(by_slug.get(slug, [])) >= 5:
            continue
        uf = c["uf"].upper()
        sub_url = IBGE_SUBDISTRITOS_UF_URL.format(uf=uf)
        try:
            sub_gpkg = download_file(sub_url, cache_dir / f"{uf}_subdistritos_CD2022.gpkg")
            sub_data = read_ibge_gpkg(sub_gpkg, {CITY_IBGE_CODES[slug]: slug}, fonte_label="ibge_subdist_cd2022")
            if sub_data.get(slug):
                by_slug.setdefault(slug, []).extend(sub_data[slug])
        except Exception as exc:
            print(f"[WARN] Subdistritos {uf} indisponível para {slug}: {exc}")

    total_sent = 0
    for c in target_cities:
        slug = c["slug"]
        rows = by_slug.get(slug, [])
        if not args.dry_run and rows:
            sb.upsert("neighborhoods", "city_slug,nome_normalizado", rows, ignore_duplicates=True)
        total_sent += len(rows)
        print(f"[OK]   {slug:20s} | IBGE={len(rows):3d} bairros (tinha {existing_counts.get(slug, 0)})")

    print(f"\nTotal de bairros oficiais IBGE enviados: {total_sent}{' (dry-run)' if args.dry_run else ''}.")

    if args.regeocode_recent:
        regeocode_city_level_occurrences(sb, dry_run=args.dry_run)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
