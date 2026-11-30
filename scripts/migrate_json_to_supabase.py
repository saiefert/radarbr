#!/usr/bin/env python3
"""
RadarBR — Migração de JSONs estáticos (data/*) para o banco privado no Supabase.

Uso:
  # Validar leitura e contagem sem enviar nada:
  python scripts/migrate_json_to_supabase.py --dry-run

  # Migrar todas as cidades para o Supabase:
  $env:SUPABASE_URL="https://hvtgmzkttvtvqbnotfjj.supabase.co"
  $env:SUPABASE_SERVICE_ROLE_KEY="sb_publishable_CnFBgq8TXpY3GX39F0Q2SA_atCUcLP5"
  python scripts/migrate_json_to_supabase.py

  # Migrar apenas uma cidade:
  python scripts/migrate_json_to_supabase.py --only-city campo-grande-ms
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import unicodedata
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT_DIR / "data"

UF_META: dict[str, tuple[str, str, str]] = {
    # UF: (regiao, timezone, utc_offset)
    "AC": ("norte", "America/Rio_Branco", "-05:00"),
    "AL": ("nordeste", "America/Maceio", "-03:00"),
    "AM": ("norte", "America/Manaus", "-04:00"),
    "AP": ("norte", "America/Belem", "-03:00"),
    "BA": ("nordeste", "America/Bahia", "-03:00"),
    "CE": ("nordeste", "America/Fortaleza", "-03:00"),
    "DF": ("centro-oeste", "America/Sao_Paulo", "-03:00"),
    "ES": ("sudeste", "America/Sao_Paulo", "-03:00"),
    "GO": ("centro-oeste", "America/Sao_Paulo", "-03:00"),
    "MA": ("nordeste", "America/Fortaleza", "-03:00"),
    "MG": ("sudeste", "America/Sao_Paulo", "-03:00"),
    "MS": ("centro-oeste", "America/Campo_Grande", "-04:00"),
    "MT": ("centro-oeste", "America/Cuiaba", "-04:00"),
    "PA": ("norte", "America/Belem", "-03:00"),
    "PB": ("nordeste", "America/Fortaleza", "-03:00"),
    "PE": ("nordeste", "America/Recife", "-03:00"),
    "PI": ("nordeste", "America/Fortaleza", "-03:00"),
    "PR": ("sul", "America/Sao_Paulo", "-03:00"),
    "RJ": ("sudeste", "America/Sao_Paulo", "-03:00"),
    "RN": ("nordeste", "America/Fortaleza", "-03:00"),
    "RO": ("norte", "America/Porto_Velho", "-04:00"),
    "RR": ("norte", "America/Boa_Vista", "-04:00"),
    "RS": ("sul", "America/Sao_Paulo", "-03:00"),
    "SC": ("sul", "America/Sao_Paulo", "-03:00"),
    "SE": ("nordeste", "America/Maceio", "-03:00"),
    "SP": ("sudeste", "America/Sao_Paulo", "-03:00"),
    "TO": ("norte", "America/Araguaina", "-03:00"),
}

CAPITAIS_SLUGS = {
    "aracaju-se", "belem-pa", "belo-horizonte-mg", "boa-vista-rr", "brasilia-df",
    "campo-grande-ms", "cuiaba-mt", "curitiba-pr", "florianopolis-sc", "fortaleza-ce",
    "goiania-go", "joao-pessoa-pb", "macapa-ap", "maceio-al", "manaus-am",
    "natal-rn", "palmas-to", "porto-alegre-rs", "porto-velho-ro", "recife-pe",
    "rio-branco-ac", "rio-de-janeiro-rj", "salvador-ba", "sao-luis-ma",
    "sao-paulo-sp", "teresina-pi", "vitoria-es",
}


def normalize_text(value: str) -> str:
    text = unicodedata.normalize("NFD", str(value or "").strip().lower())
    text = "".join(ch for ch in text if unicodedata.category(ch) != "Mn")
    return re.sub(r"\s+", " ", text).strip()


def load_json(path: Path) -> Any:
    if not path.exists():
        return None
    with path.open("r", encoding="utf-8") as fh:
        return json.load(fh)


def infer_origem(fonte: str, escopo: str) -> str:
    f = normalize_text(fonte)
    if any(k in f for k in ("ssp-", "sejusp", "sigo", "isp-rj", "microdado", "sinesp", "dados abertos")):
        return "microdado_ssp"
    if any(k in f for k in ("policia civil", "policia militar", "policia federal", "agencia pf", "pmsp", "pcsp", "pmerj", "pcerj", "pmba", "pcba", "pcpr", "pmpr")):
        return "nota_policial"
    if escopo == "evento" and any(k in f for k in ("prefeitura", "sesc", "secretaria", "mapas culturais")):
        return "agenda_oficial"
    return "midia"


def infer_esfera(titulo: str, fonte: str) -> str:
    txt = normalize_text(f"{titulo} {fonte}")
    if re.search(r"\b(policia federal|pf |operacao da pf|prf|policia rodoviaria federal)\b", txt):
        return "federal"
    return "municipal"


def build_dedup_fingerprint(city_slug: str, escopo: str, data_local: str, tipo: str, bairro: str, titulo: str) -> str:
    base = "|".join([
        city_slug,
        escopo,
        data_local,
        normalize_text(tipo),
        normalize_text(bairro),
        normalize_text(titulo)[:80],
    ])
    return hashlib.sha256(base.encode("utf-8")).hexdigest()[:32]


def parse_float(val: Any) -> float | None:
    if val is None or val == "":
        return None
    try:
        num = float(val)
        return num if num != 0.0 else None
    except (TypeError, ValueError):
        return None


def map_occurrence(
    raw: dict[str, Any],
    city_slug: str,
    city_name: str,
    uf: str,
    escopo: str,
    default_fonte: str,
    utc_offset: str,
) -> dict[str, Any] | None:
    occ_id = str(raw.get("id") or "").strip()
    titulo = str(raw.get("titulo") or "").strip()
    data_local = str(raw.get("data") or "").strip()

    if not occ_id or not titulo or not re.match(r"^\d{4}-\d{2}-\d{2}$", data_local):
        return None

    hora_raw = str(raw.get("hora") or "").strip()
    hora_match = re.match(r"^(\d{1,2}):(\d{2})", hora_raw)
    hora_local = f"{int(hora_match.group(1)):02d}:{hora_match.group(2)}" if hora_match else None

    data_hora_utc = str(raw.get("data_hora") or "").strip()
    if not data_hora_utc:
        hhmm = hora_local or "12:00"
        data_hora_utc = f"{data_local}T{hhmm}:00{utc_offset}"

    precisao = normalize_text(str(raw.get("precisao") or "bairro"))
    if precisao not in ("rua", "bairro", "cidade"):
        precisao = "rua" if raw.get("endereco") else "bairro"

    fonte = str(raw.get("fonte") or default_fonte or "").strip()
    origem = infer_origem(fonte, escopo)
    esfera = str(raw.get("esfera") or infer_esfera(titulo, fonte)).strip().lower()
    if esfera not in ("municipal", "estadual", "federal"):
        esfera = "municipal"

    geo_fonte = "ssp_oficial" if origem == "microdado_ssp" else "manual"
    lat = parse_float(raw.get("lat"))
    lng = parse_float(raw.get("lng"))
    bairro = str(raw.get("bairro") or "").strip()
    endereco = str(raw.get("endereco") or "").strip()
    tipo = str(raw.get("tipo") or "outro").strip().lower()

    gravidade = raw.get("gravidade")
    if gravidade not in ("fatal", "grave", "leve", "sem_vitimas"):
        gravidade = None

    gratuito = raw.get("gratuito")
    if not isinstance(gratuito, bool):
        gratuito = None

    data_fim = str(raw.get("data_fim") or "").strip()
    if not re.match(r"^\d{4}-\d{2}-\d{2}$", data_fim):
        data_fim = None

    return {
        "id": occ_id,
        "city_slug": city_slug,
        "escopo": escopo,
        "esfera": esfera,
        "tipo": tipo,
        "titulo": titulo[:280],
        "resumo": str(raw.get("descricao") or raw.get("resumo") or "").strip()[:1000] or None,
        "data_hora_utc": data_hora_utc,
        "data_local": data_local,
        "hora_local": hora_local,
        "data_fim_local": data_fim,
        "hora_fim_local": str(raw.get("hora_fim") or "").strip()[:5] or None,
        "cidade_nome": str(raw.get("cidade") or city_name).strip(),
        "uf": uf,
        "local_nome": str(raw.get("local_nome") or "").strip()[:180] or None,
        "bairro": bairro[:140],
        "endereco": endereco[:260],
        "lat": lat,
        "lng": lng,
        "precisao": precisao,
        "geo_fonte": geo_fonte,
        "origem": origem,
        "gratuito": gratuito,
        "gravidade": gravidade,
        "fonte_principal": fonte[:140],
        "link_principal": str(raw.get("link") or "").strip()[:600],
        "dedup_fingerprint": build_dedup_fingerprint(city_slug, escopo, data_local, tipo, bairro, titulo),
    }


def sb_headers(service_key: str, prefer: str | None = None) -> dict[str, str]:
    headers = {
        "apikey": service_key,
        "Content-Type": "application/json",
    }
    if not service_key.startswith("sb_secret_") and service_key.count(".") == 2:
        headers["Authorization"] = f"Bearer {service_key}"
    if prefer:
        headers["Prefer"] = prefer
    return headers


def sb_upsert(base_url: str, service_key: str, table: str, on_conflict: str, rows: list[dict[str, Any]], batch_size: int = 200) -> int:
    if not rows:
        return 0
    endpoint = f"{base_url.rstrip('/')}/rest/v1/{table}?on_conflict={on_conflict}"
    total = 0
    for i in range(0, len(rows), batch_size):
        chunk = rows[i : i + batch_size]
        data = json.dumps(chunk, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(
            endpoint,
            data=data,
            method="POST",
            headers=sb_headers(service_key, prefer="resolution=merge-duplicates,return=minimal"),
        )
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                if resp.status >= 300:
                    raise RuntimeError(f"HTTP {resp.status} ao enviar lote para {table}")
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"Erro Supabase em {table} (HTTP {exc.code}): {body[:400]}") from exc
        total += len(chunk)
    return total


def load_local_dev_vars() -> dict[str, str]:
    values: dict[str, str] = {}
    for candidate in (ROOT_DIR / "worker" / ".dev.vars", ROOT_DIR / ".dev.vars", ROOT_DIR / ".env"):
        if not candidate.exists():
            continue
        for line in candidate.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            k = k.strip()
            v = v.strip().strip('"').strip("'")
            if k and k not in values:
                values[k] = v
    return values


def main() -> int:
    parser = argparse.ArgumentParser(description="Migra dados JSON do RadarBR para o Supabase.")
    parser.add_argument("--dry-run", action="store_true", help="Valida e contabiliza sem enviar ao Supabase.")
    parser.add_argument("--only-city", type=str, default="", help="Slug de uma cidade específica para migrar.")
    args = parser.parse_args()

    registry = load_json(DATA_DIR / "cidades.json")
    if not registry or not isinstance(registry.get("cidades"), list):
        print("Erro: data/cidades.json ausente ou inválido.", file=sys.stderr)
        return 1

    dev_vars = load_local_dev_vars()
    base_url = (os.environ.get("SUPABASE_URL") or dev_vars.get("SUPABASE_URL") or "").strip()
    service_key = (os.environ.get("SUPABASE_SERVICE_ROLE_KEY") or dev_vars.get("SUPABASE_SERVICE_ROLE_KEY") or "").strip()
    if not args.dry_run and (not base_url or not service_key):
        print("Erro: defina SUPABASE_URL e SUPABASE_SERVICE_ROLE_KEY ou rode com --dry-run.", file=sys.stderr)
        return 1

    cities_rows: list[dict[str, Any]] = []
    neighborhoods_rows: list[dict[str, Any]] = []
    occurrences_by_id: dict[str, dict[str, Any]] = {}
    skipped_occurrences = 0

    for c in registry["cidades"]:
        slug = str(c.get("slug") or "").strip().lower()
        if not slug:
            continue
        if args.only_city and slug != args.only_city.strip().lower():
            continue

        uf = str(c.get("uf") or "").strip().upper()
        regiao, tz, offset = UF_META.get(uf, ("sudeste", "America/Sao_Paulo", "-03:00"))
        centro = c.get("centro") or {}
        lat = parse_float(centro.get("lat")) or -15.7939
        lng = parse_float(centro.get("lng")) or -47.8828

        cities_rows.append({
            "slug": slug,
            "nome": str(c.get("nome") or slug),
            "uf": uf,
            "regiao": regiao,
            "rotulo": str(c.get("rotulo") or f"{c.get('nome')} — {uf}"),
            "capital": slug in CAPITAIS_SLUGS,
            "lat": lat,
            "lng": lng,
            "zoom": int(c.get("zoom") or 12),
            "timezone": tz,
            "ativa": bool(c.get("ativa", True)),
        })

        city_dir = DATA_DIR / slug
        city_geo = load_json(city_dir / "cidade.json") or {}
        seen_bairros: set[str] = set()
        for b_name, coords in (city_geo.get("bairros") or {}).items():
            if not isinstance(coords, dict):
                continue
            b_lat = parse_float(coords.get("lat"))
            b_lng = parse_float(coords.get("lng"))
            norm = normalize_text(b_name)
            if not norm or b_lat is None or b_lng is None or norm in seen_bairros:
                continue
            seen_bairros.add(norm)
            neighborhoods_rows.append({
                "city_slug": slug,
                "nome_normalizado": norm,
                "nome_exibicao": str(b_name).strip().title(),
                "lat": b_lat,
                "lng": b_lng,
                "fonte": "cidade_json",
            })

        city_counts = {"crime": 0, "evento": 0, "transito": 0}
        for filename, escopo, list_keys in (
            ("crimes.json", "crime", ("ocorrencias", "crimes")),
            ("eventos.json", "evento", ("ocorrencias", "eventos")),
            ("transito.json", "transito", ("ocorrencias", "acidentes")),
        ):
            feed = load_json(city_dir / filename)
            if not feed:
                continue
            if isinstance(feed, list):
                items = feed
                default_fonte = ""
            else:
                items = next((feed.get(k) for k in list_keys if isinstance(feed.get(k), list)), [])
                default_fonte = str(feed.get("fonte") or "")

            for raw in items:
                if not isinstance(raw, dict):
                    skipped_occurrences += 1
                    continue
                mapped = map_occurrence(
                    raw,
                    city_slug=slug,
                    city_name=str(c.get("nome") or slug),
                    uf=uf,
                    escopo=escopo,
                    default_fonte=default_fonte,
                    utc_offset=offset,
                )
                if not mapped:
                    skipped_occurrences += 1
                    continue
                occurrences_by_id[mapped["id"]] = mapped
                city_counts[escopo] += 1

        print(
            f"[OK] {slug:20s} | bairros={len(seen_bairros):3d} | "
            f"crimes={city_counts['crime']:4d} | eventos={city_counts['evento']:3d} | transito={city_counts['transito']:3d}"
        )

    occ_rows = list(occurrences_by_id.values())
    print(
        f"\nResumo: {len(cities_rows)} cidades | {len(neighborhoods_rows)} bairros | "
        f"{len(occ_rows)} ocorrências válidas ({skipped_occurrences} ignoradas)."
    )

    if args.dry_run:
        print("Modo --dry-run concluído com sucesso (nenhum dado foi enviado).")
        return 0

    print("\nEnviando para o Supabase...")
    n_cities = sb_upsert(base_url, service_key, "cities", "slug", cities_rows)
    n_bairros = sb_upsert(base_url, service_key, "neighborhoods", "city_slug,nome_normalizado", neighborhoods_rows)
    n_occ = sb_upsert(base_url, service_key, "occurrences", "id", occ_rows)
    print(f"Concluído! Upserts: cities={n_cities}, neighborhoods={n_bairros}, occurrences={n_occ}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
