#!/usr/bin/env python3
"""
RadarBR — Seeder Nacional dos 5.570 Municípios do Brasil (IBGE + Censo 2022).

Popula `public.cities` com todos os municípios oficiais do IBGE, ordenados por
prioridade de coleta:
  1. Capitais estaduais (mais populosas primeiro)
  2. Demais municípios (mais populosos primeiro)

Fontes oficiais gratuitas (Python stdlib pura, zero dependências externas):
  - Localidades IBGE: servicodados.ibge.gov.br/api/v1/localidades/municipios
  - População Censo 2022: servicodados.ibge.gov.br/api/v3/agregados/4714/periodos/2022/variaveis/93
  - Centróides IBGE: municipios.csv (fallback para centróide estadual se indisponível)

Uso:
  # Validar contagem e top 20 sem gravar no banco:
  python scripts/seed_brazil_municipalities.py --dry-run

  # Enviar todos os 5.570 municípios para o Supabase:
  python scripts/seed_brazil_municipalities.py

  # Enviar apenas um estado ou cidades acima de 50 mil habitantes:
  python scripts/seed_brazil_municipalities.py --only-uf PR
  python scripts/seed_brazil_municipalities.py --min-pop 50000
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import re
import sys
import urllib.request
from typing import Any

from radarbr_lib import (
    DEFAULT_USER_AGENT,
    SupabaseClient,
    get_env,
    load_local_dev_vars,
    normalize_text,
)

IBGE_MUNICIPIOS_URL = "https://servicodados.ibge.gov.br/api/v1/localidades/municipios?orderBy=nome"
IBGE_POP_CENSO_2022_URL = (
    "https://servicodados.ibge.gov.br/api/v3/agregados/4714/periodos/2022/variaveis/93?localidades=N6[all]"
)
CENTROIDS_CSV_URL = "https://raw.githubusercontent.com/kelvins/municipios-brasileiros/main/csv/municipios.csv"

CAPITAL_IBGE_CODES: set[str] = {
    "1100205",  # Porto Velho - RO
    "1200401",  # Rio Branco - AC
    "1302603",  # Manaus - AM
    "1400100",  # Boa Vista - RR
    "1501402",  # Belém - PA
    "1600303",  # Macapá - AP
    "1721000",  # Palmas - TO
    "2111300",  # São Luís - MA
    "2211001",  # Teresina - PI
    "2304400",  # Fortaleza - CE
    "2408102",  # Natal - RN
    "2507507",  # João Pessoa - PB
    "2611606",  # Recife - PE
    "2704302",  # Maceió - AL
    "2800308",  # Aracaju - SE
    "2927408",  # Salvador - BA
    "3106200",  # Belo Horizonte - MG
    "3205309",  # Vitória - ES
    "3304557",  # Rio de Janeiro - RJ
    "3550308",  # São Paulo - SP
    "4106902",  # Curitiba - PR
    "4205407",  # Florianópolis - SC
    "4314902",  # Porto Alegre - RS
    "5002704",  # Campo Grande - MS
    "5103403",  # Cuiabá - MT
    "5208707",  # Goiânia - GO
    "5300108",  # Brasília - DF
}

UF_INFO: dict[str, tuple[str, str, float, float]] = {
    # UF: (regiao, timezone, fallback_lat, fallback_lng)
    "AC": ("norte", "America/Rio_Branco", -9.9754, -67.8249),
    "AL": ("nordeste", "America/Maceio", -9.6498, -35.7089),
    "AM": ("norte", "America/Manaus", -3.1190, -60.0217),
    "AP": ("norte", "America/Belem", 0.0349, -51.0694),
    "BA": ("nordeste", "America/Bahia", -12.9714, -38.5014),
    "CE": ("nordeste", "America/Fortaleza", -3.7319, -38.5267),
    "DF": ("centro-oeste", "America/Sao_Paulo", -15.7939, -47.8828),
    "ES": ("sudeste", "America/Sao_Paulo", -20.3155, -40.3128),
    "GO": ("centro-oeste", "America/Sao_Paulo", -16.6869, -49.2648),
    "MA": ("nordeste", "America/Fortaleza", -2.5307, -44.3068),
    "MG": ("sudeste", "America/Sao_Paulo", -19.9167, -43.9345),
    "MS": ("centro-oeste", "America/Campo_Grande", -20.4697, -54.6201),
    "MT": ("centro-oeste", "America/Cuiaba", -15.6014, -56.0979),
    "PA": ("norte", "America/Belem", -1.4558, -48.4902),
    "PB": ("nordeste", "America/Fortaleza", -7.1195, -34.8450),
    "PE": ("nordeste", "America/Recife", -8.0476, -34.8770),
    "PI": ("nordeste", "America/Fortaleza", -5.0920, -42.8038),
    "PR": ("sul", "America/Sao_Paulo", -25.4284, -49.2733),
    "RJ": ("sudeste", "America/Sao_Paulo", -22.9068, -43.1729),
    "RN": ("nordeste", "America/Fortaleza", -5.7793, -35.2009),
    "RO": ("norte", "America/Porto_Velho", -8.7612, -63.9004),
    "RR": ("norte", "America/Boa_Vista", 2.8235, -60.6758),
    "RS": ("sul", "America/Sao_Paulo", -30.0346, -51.2177),
    "SC": ("sul", "America/Sao_Paulo", -27.5954, -48.5480),
    "SE": ("nordeste", "America/Maceio", -10.9472, -37.0731),
    "SP": ("sudeste", "America/Sao_Paulo", -23.5505, -46.6333),
    "TO": ("norte", "America/Araguaina", -10.2491, -48.3243),
}


def make_city_slug(nome: str, uf: str) -> str:
    norm = normalize_text(nome)
    norm = re.sub(r"[^a-z0-9]+", "-", norm).strip("-")
    return f"{norm}-{uf.lower()}"


def compute_city_priority(capital: bool, populacao: int) -> int:
    """1 = Capital estadual; 2 = Cidade populosa / polo (>= 100k); 3 = Demais municípios."""
    if capital:
        return 1
    if populacao >= 100_000:
        return 2
    return 3


def sort_cities_by_update_priority(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Ordem oficial de atualização: Capitais mais populosas primeiro, depois cidades mais populosas."""
    return sorted(
        rows,
        key=lambda c: (
            0 if c.get("capital") else 1,
            -int(c.get("populacao") or 0),
            str(c.get("nome") or ""),
        ),
    )


def fetch_bytes(url: str, timeout: int = 45) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": DEFAULT_USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def fetch_ibge_municipalities() -> list[dict[str, Any]]:
    raw = json.loads(fetch_bytes(IBGE_MUNICIPIOS_URL, timeout=60).decode("utf-8"))
    out: list[dict[str, Any]] = []
    for item in raw:
        code = str(item.get("id") or "").strip()
        nome = str(item.get("nome") or "").strip()
        uf = ""
        try:
            uf = item["microrregiao"]["mesorregiao"]["UF"]["sigla"].strip().upper()
        except Exception:
            try:
                uf = item["regiao-imediata"]["regiao-intermediaria"]["UF"]["sigla"].strip().upper()
            except Exception:
                uf = ""
        # Mesorregião IBGE: é a unidade de área usada nos avisos do INMET (ingest_inmet_alerts.py)
        try:
            meso = str(item["microrregiao"]["mesorregiao"]["nome"] or "").strip()
        except Exception:
            meso = ""
        if len(code) == 7 and nome and uf in UF_INFO:
            out.append({"codigo_ibge": code, "nome": nome, "uf": uf, "mesorregiao": meso})
    return out


def fetch_censo_2022_populations() -> dict[str, int]:
    """Retorna {codigo_ibge: populacao_censo_2022} da API oficial IBGE Agregados 4714."""
    try:
        raw = json.loads(fetch_bytes(IBGE_POP_CENSO_2022_URL, timeout=60).decode("utf-8"))
        pops: dict[str, int] = {}
        series = raw[0]["resultados"][0]["series"]
        for entry in series:
            code = str(entry["localidade"]["id"]).strip()
            val = entry.get("serie", {}).get("2022")
            if code and val and str(val).isdigit():
                pops[code] = int(val)
        return pops
    except Exception as exc:
        print(f"[WARN] Falha ao baixar população Censo 2022 do IBGE: {exc}", file=sys.stderr)
        return {}


def fetch_centroids_map() -> dict[str, tuple[float, float]]:
    """Retorna {codigo_ibge: (lat, lng)} dos 5.570 municípios brasileiros."""
    try:
        text = fetch_bytes(CENTROIDS_CSV_URL, timeout=45).decode("utf-8-sig")
        reader = csv.DictReader(io.StringIO(text))
        coords: dict[str, tuple[float, float]] = {}
        for row in reader:
            code = str(row.get("codigo_ibge") or "").strip()
            try:
                lat = float(row["latitude"])
                lng = float(row["longitude"])
                if len(code) == 7 and -35.0 <= lat <= 6.0 and -75.0 <= lng <= -32.0:
                    coords[code] = (round(lat, 5), round(lng, 5))
            except Exception:
                continue
        return coords
    except Exception as exc:
        print(f"[WARN] Falha ao baixar centróides municipais: {exc}", file=sys.stderr)
        return {}


def build_city_rows(
    municipalities: list[dict[str, Any]],
    populations: dict[str, int],
    centroids: dict[str, tuple[float, float]],
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    seen_slugs: set[str] = set()

    for m in municipalities:
        code = m["codigo_ibge"]
        nome = m["nome"]
        uf = m["uf"]
        regiao, tz, fb_lat, fb_lng = UF_INFO[uf]
        lat, lng = centroids.get(code, (fb_lat, fb_lng))
        capital = code in CAPITAL_IBGE_CODES
        pop = populations.get(code, 0)
        prio = compute_city_priority(capital, pop)
        zoom = 11 if pop >= 1_000_000 else (12 if (capital or pop >= 200_000) else 13)
        delta = 0.35 if pop >= 1_000_000 else (0.24 if capital else 0.16)

        slug = make_city_slug(nome, uf)
        if slug in seen_slugs:
            slug = f"{slug}-{code}"
        seen_slugs.add(slug)

        rows.append(
            {
                "slug": slug,
                "codigo_ibge": code,
                "nome": nome,
                "uf": uf,
                "regiao": regiao,
                "rotulo": f"{nome} — {uf}",
                "capital": capital,
                "populacao": pop,
                "prioridade_coleta": prio,
                "lat": lat,
                "lng": lng,
                "zoom": zoom,
                "timezone": tz,
                "bbox_json": {
                    "min_lat": round(lat - delta, 4),
                    "max_lat": round(lat + delta, 4),
                    "min_lng": round(lng - delta, 4),
                    "max_lng": round(lng + delta, 4),
                },
                "ativa": True,
            }
        )

    return sort_cities_by_update_priority(rows)


def main() -> int:
    parser = argparse.ArgumentParser(description="Popula todos os 5.570 municípios do Brasil (IBGE) em public.cities.")
    parser.add_argument("--only-uf", default="", help="Filtra por uma UF específica (ex.: MS, PR, SP).")
    parser.add_argument("--min-pop", type=int, default=0, help="Filtra municípios com população >= N (0 = todos).")
    parser.add_argument("--dry-run", action="store_true", help="Apenas baixa, ordena e valida sem enviar ao Supabase.")
    args = parser.parse_args()

    print("Baixando localidades oficiais do IBGE (5.570 municípios)...")
    municipalities = fetch_ibge_municipalities()
    print(f"  -> {len(municipalities)} municípios obtidos do IBGE.")

    print("Baixando populações oficiais do Censo 2022 (IBGE SIDRA 4714)...")
    populations = fetch_censo_2022_populations()
    print(f"  -> {len(populations)} populações carregadas.")

    print("Baixando centróides municipais (lat/lng)...")
    centroids = fetch_centroids_map()
    print(f"  -> {len(centroids)} centróides carregados.")

    rows = build_city_rows(municipalities, populations, centroids)

    if args.only_uf:
        uf_wanted = args.only_uf.strip().upper()
        rows = [r for r in rows if r["uf"] == uf_wanted]
    if args.min_pop > 0:
        rows = [r for r in rows if r["capital"] or r["populacao"] >= args.min_pop]

    capitals_n = sum(1 for r in rows if r["capital"])
    tier2_n = sum(1 for r in rows if r["prioridade_coleta"] == 2)
    tier3_n = sum(1 for r in rows if r["prioridade_coleta"] == 3)
    print(f"\nResumo: {len(rows)} municípios (Capitais={capitals_n} | Populosas>=100k={tier2_n} | Demais={tier3_n})")
    print("Top 15 na ordem de atualização (Capitais mais populosas -> Cidades mais populosas):")
    for idx, r in enumerate(rows[:15], start=1):
        tag = "CAP" if r["capital"] else f"T{r['prioridade_coleta']}"
        print(f"  {idx:2d}. [{tag}] {r['rotulo']:28s} | pop={r['populacao']:>10,d} | ibge={r['codigo_ibge']}")

    if args.dry_run:
        print("\nModo --dry-run concluído (nenhum dado enviado ao Supabase).")
        return 0

    dev_vars = load_local_dev_vars()
    sb_url = get_env("SUPABASE_URL", dev_vars)
    sb_key = get_env("SUPABASE_SERVICE_ROLE_KEY", dev_vars)
    if not sb_url or not sb_key:
        print("Erro: defina SUPABASE_URL e SUPABASE_SERVICE_ROLE_KEY.", file=sys.stderr)
        return 1

    sb = SupabaseClient(sb_url, sb_key)
    sent = sb.upsert("cities", "slug", rows, batch_size=200)
    print(f"\nConcluído! {sent} municípios sincronizados em public.cities.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
