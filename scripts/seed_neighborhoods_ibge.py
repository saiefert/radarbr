#!/usr/bin/env python3
"""
RadarBR — Seed de Bairros das 27 Capitais + Maringá (Camada 2 gratuita via OpenStreetMap/Overpass).

Popula `public.neighborhoods` para todas as cidades ativas que ainda têm poucos ou zero bairros,
preservando os bairros curados já existentes (`ignore_duplicates=True`).
Opcionalmente re-geocodifica ocorrências recentes que ainda estão com `precisao='cidade'`.

Uso:
  python scripts/seed_neighborhoods_ibge.py --dry-run
  python scripts/seed_neighborhoods_ibge.py --regeocode-recent
  python scripts/seed_neighborhoods_ibge.py --only-city curitiba-pr --force
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

from radarbr_lib import (
    DEFAULT_USER_AGENT,
    SupabaseClient,
    deterministic_jitter,
    get_env,
    haversine_km,
    load_local_dev_vars,
    normalize_text,
)

OVERPASS_MIRRORS = (
    "https://overpass-api.de/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
    "https://lz4.overpass-api.de/api/interpreter",
)

WIDE_METRO_SLUGS = {"brasilia-df", "sao-paulo-sp", "rio-de-janeiro-rj", "manaus-am", "salvador-ba"}


def fetch_overpass_neighborhoods(city: dict[str, Any]) -> list[dict[str, Any]]:
    lat = float(city["lat"])
    lng = float(city["lng"])
    radius_deg = 0.34 if city["slug"] in WIDE_METRO_SLUGS else 0.24
    max_km = 40.0 if city["slug"] in WIDE_METRO_SLUGS else 28.0

    min_lat = round(lat - radius_deg, 5)
    max_lat = round(lat + radius_deg, 5)
    min_lng = round(lng - radius_deg, 5)
    max_lng = round(lng + radius_deg, 5)

    query = f"""
[out:json][timeout:30];
(
  node["place"~"^(suburb|neighbourhood|quarter)$"]["name"]({min_lat},{min_lng},{max_lat},{max_lng});
  way["place"~"^(suburb|neighbourhood|quarter)$"]["name"]({min_lat},{min_lng},{max_lat},{max_lng});
  relation["place"~"^(suburb|neighbourhood|quarter)$"]["name"]({min_lat},{min_lng},{max_lat},{max_lng});
);
out center tags;
""".strip()

    data = urllib.parse.urlencode({"data": query}).encode("utf-8")
    payload = None
    last_err = None

    for mirror in OVERPASS_MIRRORS:
        req = urllib.request.Request(
            mirror,
            data=data,
            method="POST",
            headers={
                "User-Agent": DEFAULT_USER_AGENT,
                "Content-Type": "application/x-www-form-urlencoded",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=35) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
            break
        except Exception as exc:
            last_err = exc
            time.sleep(1.5)
            continue

    if payload is None:
        raise RuntimeError(f"Overpass indisponível para {city['slug']}: {last_err}")

    elements = payload.get("elements") or []
    by_norm: dict[str, dict[str, Any]] = {}

    for el in elements:
        tags = el.get("tags") or {}
        raw_name = str(tags.get("name") or "").strip()
        if not raw_name or len(raw_name) < 3 or len(raw_name) > 80:
            continue

        # Ignora nomes que são explicitamente o nome de outro município ou lixo numérico
        norm = normalize_text(raw_name)
        if not norm or len(norm) < 3 or norm.isdigit():
            continue

        el_lat = el.get("lat") if el.get("lat") is not None else (el.get("center") or {}).get("lat")
        el_lng = el.get("lon") if el.get("lon") is not None else (el.get("center") or {}).get("lon")
        if el_lat is None or el_lng is None:
            continue

        el_lat_f, el_lng_f = float(el_lat), float(el_lng)
        if haversine_km(el_lat_f, el_lng_f, lat, lng) > max_km:
            continue

        aliases: list[str] = []
        for alias_key in ("short_name", "alt_name", "official_name"):
            av = str(tags.get(alias_key) or "").strip()
            if av and normalize_text(av) != norm:
                aliases.append(av[:80])

        # Prefere suburb > quarter > neighbourhood quando há duplicata de nome
        place_rank = {"suburb": 3, "quarter": 2, "neighbourhood": 1}.get(str(tags.get("place") or ""), 0)
        prev = by_norm.get(norm)
        if prev is None or place_rank > prev["_rank"]:
            by_norm[norm] = {
                "_rank": place_rank,
                "city_slug": city["slug"],
                "nome_normalizado": norm,
                "nome_exibicao": raw_name[:120],
                "lat": round(el_lat_f, 6),
                "lng": round(el_lng_f, 6),
                "aliases": aliases[:5],
                "fonte": "osm_overpass",
            }

    cleaned = []
    for row in by_norm.values():
        row.pop("_rank", None)
        cleaned.append(row)
    return cleaned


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
    parser = argparse.ArgumentParser(description="Seed de bairros das 27 capitais + Maringá via OSM/Overpass.")
    parser.add_argument("--only-city", default="", help="Slug específico de uma cidade.")
    parser.add_argument("--min-existing", type=int, default=30, help="Pula cidades que já possuem >= N bairros.")
    parser.add_argument("--force", action="store_true", help="Consulta Overpass mesmo para cidades já populadas.")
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

    # Contagem atual de bairros por cidade
    existing_nb = sb.get("/rest/v1/neighborhoods?select=city_slug&limit=10000") or []
    existing_counts: dict[str, int] = {}
    for row in existing_nb:
        slug = row.get("city_slug")
        if slug:
            existing_counts[slug] = existing_counts.get(slug, 0) + 1

    total_inserted = 0
    for city in cities:
        slug = city["slug"]
        cur = existing_counts.get(slug, 0)
        if not args.force and cur >= args.min_existing:
            print(f"[SKIP] {slug:20s} | já possui {cur:3d} bairros")
            continue

        try:
            rows = fetch_overpass_neighborhoods(city)
            if not args.dry_run and rows:
                sb.upsert("neighborhoods", "city_slug,nome_normalizado", rows, ignore_duplicates=True)
            total_inserted += len(rows)
            print(f"[OK]   {slug:20s} | coletados={len(rows):3d} bairros (tinha {cur})")
        except Exception as exc:
            print(f"[ERR]  {slug:20s} | {exc}", file=sys.stderr)

        # Pausa educada para respeitar limite da Overpass API pública
        time.sleep(1.5)

    print(f"\nTotal de bairros preparados/enviados: {total_inserted}{' (dry-run)' if args.dry_run else ''}.")

    if args.regeocode_recent:
        regeocode_city_level_occurrences(sb, dry_run=args.dry_run)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
