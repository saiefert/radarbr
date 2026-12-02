#!/usr/bin/env python3
"""
RadarBR — Dicionário de logradouros e localidades a partir do CNEFE 2022 (IBGE, dado aberto oficial).

O Cadastro Nacional de Endereços para Fins Estatísticos traz cada endereço do Censo 2022 com tipo e nome do
logradouro, número, CEP, localidade/bairro e latitude/longitude. Para cada município monitorado:
  1. baixa o CSV do município (ftp.ibge.gov.br/.../Arquivos_CNEFE/CSV/Municipio/UF/<código>_<NOME>.zip);
  2. agrega por logradouro (centróide geral + centróide de cada trecho por localidade) e por localidade;
  3. grava um JSON compacto e comprimido por cidade no Storage do Supabase (bucket privado `cnefe`):
     ~60 KB por cidade de 400 mil habitantes, ~20 MB nas 319 (como tabela seriam ~250 MB do banco).

A coleta (radarbr_lib.CnefeGazetteer) baixa só o arquivo das cidades que está processando e geocodifica
"Av. Brasil" / "Rua Néo Alves Martins" sem OSM nem Google, com o trecho do bairro citado quando houver.

Uso:
  python scripts/build_cnefe_gazetteer.py --min-pop 100000
  python scripts/build_cnefe_gazetteer.py --only-city maringa-pr --keep-local
"""

from __future__ import annotations

import argparse
import csv
import gzip
import io
import json
import re
import sys
import tempfile
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path
from typing import Any

from radarbr_lib import ROOT_DIR, SupabaseClient, get_env, load_local_dev_vars, normalize_text

CNEFE_BASE = (
    "https://ftp.ibge.gov.br/Cadastro_Nacional_de_Enderecos_para_Fins_Estatisticos/Censo_Demografico_2022/"
    "Arquivos_CNEFE/CSV/Municipio/"
)
BUCKET = "cnefe"
USER_AGENT = "Mozilla/5.0 (compatible; RadarBR-cnefe/1.0)"
UF_CODES = {
    "RO": "11",
    "AC": "12",
    "AM": "13",
    "RR": "14",
    "PA": "15",
    "AP": "16",
    "TO": "17",
    "MA": "21",
    "PI": "22",
    "CE": "23",
    "RN": "24",
    "PB": "25",
    "PE": "26",
    "AL": "27",
    "SE": "28",
    "BA": "29",
    "MG": "31",
    "ES": "32",
    "RJ": "33",
    "SP": "35",
    "PR": "41",
    "SC": "42",
    "RS": "43",
    "MS": "50",
    "MT": "51",
    "GO": "52",
    "DF": "53",
}


def http_get(url: str, timeout: int = 120) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def zip_url_for(code: str, uf: str, listings: dict[str, str]) -> str | None:
    """O nome do arquivo tem o nome do município (com acento codificado): acha pelo prefixo do código."""
    folder = f"{UF_CODES[uf]}_{uf}/"
    if folder not in listings:
        listings[folder] = http_get(CNEFE_BASE + folder, timeout=60).decode("utf-8", errors="replace")
    m = re.search(rf'href="({code}_[^"]+\.zip)"', listings[folder])
    return CNEFE_BASE + folder + m.group(1) if m else None


def street_display(row: dict[str, str]) -> str:
    parts = [row["NOM_TIPO_SEGLOGR"], row["NOM_TITULO_SEGLOGR"], row["NOM_SEGLOGR"]]
    return " ".join(p.strip() for p in parts if p and p.strip()).title()


def aggregate(zip_path: Path) -> dict[str, Any]:
    """{"ruas": {norm: [exibição, lat, lng, n, {loc_norm: [lat, lng, n]} | loc_norm]},
    "localidades": {norm: [exibição, lat, lng, n]}}"""
    streets: dict[str, dict[str, Any]] = {}
    locs: dict[str, list[Any]] = {}
    with zipfile.ZipFile(zip_path) as z, z.open(z.namelist()[0]) as f:
        for row in csv.DictReader(io.TextIOWrapper(f, encoding="latin-1"), delimiter=";"):
            lat, lng = row.get("LATITUDE"), row.get("LONGITUDE")
            if not lat or not lng:
                continue
            try:
                la, ln = float(lat), float(lng)
            except ValueError:
                continue
            disp = street_display(row)
            norm = normalize_text(disp)
            loc_disp = (row.get("DSC_LOCALIDADE") or "").strip().title()
            loc_norm = normalize_text(loc_disp)
            if norm:
                s = streets.setdefault(norm, {"d": disp, "la": 0.0, "ln": 0.0, "n": 0, "loc": {}})
                s["la"] += la
                s["ln"] += ln
                s["n"] += 1
                if loc_norm:
                    t = s["loc"].setdefault(loc_norm, [0.0, 0.0, 0])
                    t[0] += la
                    t[1] += ln
                    t[2] += 1
            if loc_norm:
                acc = locs.setdefault(loc_norm, [loc_disp, 0.0, 0.0, 0])
                acc[1] += la
                acc[2] += ln
                acc[3] += 1
    out_streets = {}
    for norm, s in streets.items():
        segs = {k: [round(v[0] / v[2], 5), round(v[1] / v[2], 5), v[2]] for k, v in s["loc"].items()}
        entry: list[Any] = [s["d"], round(s["la"] / s["n"], 5), round(s["ln"] / s["n"], 5), s["n"]]
        if len(segs) > 1:  # rua que atravessa vários bairros: guarda o trecho de cada um
            entry.append(segs)
        elif segs:  # rua de um bairro só: guarda o nome da localidade
            entry.append(next(iter(segs)))
        out_streets[norm] = entry
    out_locs = {k: [v[0], round(v[1] / v[3], 5), round(v[2] / v[3], 5), v[3]] for k, v in locs.items()}
    return {"v": 1, "ruas": out_streets, "localidades": out_locs}


def ensure_bucket(sb_url: str, key: str) -> None:
    req = urllib.request.Request(
        f"{sb_url}/storage/v1/bucket",
        data=json.dumps({"id": BUCKET, "name": BUCKET, "public": False}).encode(),
        method="POST",
        headers={"Authorization": f"Bearer {key}", "apikey": key, "Content-Type": "application/json"},
    )
    try:
        urllib.request.urlopen(req, timeout=30).read()
        print(f"Bucket privado '{BUCKET}' criado no Storage.")
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        if exc.code not in (400, 409) or "exist" not in body.lower():
            raise RuntimeError(f"Storage: não consegui criar o bucket: {exc.code} {body[:200]}") from exc


def upload(sb_url: str, key: str, path: str, data: bytes) -> None:
    req = urllib.request.Request(
        f"{sb_url}/storage/v1/object/{BUCKET}/{urllib.parse.quote(path)}",
        data=data,
        method="POST",
        headers={
            "Authorization": f"Bearer {key}",
            "apikey": key,
            "Content-Type": "application/gzip",
            "x-upsert": "true",
        },
    )
    urllib.request.urlopen(req, timeout=120).read()


def main() -> int:
    parser = argparse.ArgumentParser(description="Dicionário de logradouros/localidades do CNEFE 2022 por cidade.")
    parser.add_argument("--min-pop", type=int, default=100_000)
    parser.add_argument("--only-city", default="")
    parser.add_argument("--keep-local", action="store_true", help="Também grava em data_cache/cnefe/ (fora do git).")
    parser.add_argument("--skip-existing", action="store_true", help="Pula cidades que já estão no Storage.")
    args = parser.parse_args()

    dev_vars = load_local_dev_vars()
    sb_url = get_env("SUPABASE_URL", dev_vars).rstrip("/")
    key = get_env("SUPABASE_SERVICE_ROLE_KEY", dev_vars)
    sb = SupabaseClient(sb_url, key)
    cities = sb.get_all("/rest/v1/cities?select=slug,nome,uf,capital,populacao,codigo_ibge&ativa=eq.true", order="slug")
    targets = [
        c for c in cities if c.get("codigo_ibge") and (c["capital"] or int(c.get("populacao") or 0) >= args.min_pop)
    ]
    if args.only_city:
        targets = [c for c in targets if c["slug"] == args.only_city]
    ensure_bucket(sb_url, key)

    existing: set[str] = set()
    if args.skip_existing:
        req = urllib.request.Request(
            f"{sb_url}/storage/v1/object/list/{BUCKET}",
            data=json.dumps({"prefix": "", "limit": 1000}).encode(),
            method="POST",
            headers={"Authorization": f"Bearer {key}", "apikey": key, "Content-Type": "application/json"},
        )
        existing = {o["name"] for o in json.loads(urllib.request.urlopen(req, timeout=60).read())}

    local_dir = ROOT_DIR / "data_cache" / "cnefe"
    if args.keep_local:
        local_dir.mkdir(parents=True, exist_ok=True)
    listings: dict[str, str] = {}
    total_bytes = done = 0
    for c in sorted(targets, key=lambda c: -int(c.get("populacao") or 0)):
        name = f"{c['slug']}.json.gz"
        if name in existing:
            continue
        try:
            url = zip_url_for(str(c["codigo_ibge"]).strip(), c["uf"], listings)
            if not url:
                print(f"[WARN] {c['slug']}: arquivo do CNEFE não encontrado")
                continue
            with tempfile.TemporaryDirectory() as tmp:
                zpath = Path(tmp) / "m.zip"
                zpath.write_bytes(http_get(url, timeout=900))
                data = aggregate(zpath)
            blob = gzip.compress(json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8"), 9)
            upload(sb_url, key, name, blob)
            if args.keep_local:
                (local_dir / name).write_bytes(blob)
            total_bytes += len(blob)
            done += 1
            print(
                f"[OK] {c['slug']:28s} ruas={len(data['ruas']):>6,} localidades={len(data['localidades']):>5,} "
                f"{len(blob) / 1024:>7.0f} KB",
                flush=True,
            )
        except Exception as exc:
            print(f"[WARN] {c['slug']}: {exc}", flush=True)
    print(f"\nCidades enviadas: {done} | total {total_bytes / 1024 / 1024:.1f} MB no bucket '{BUCKET}'")
    return 0


if __name__ == "__main__":
    sys.exit(main())
