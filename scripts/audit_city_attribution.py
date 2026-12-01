#!/usr/bin/env python3
"""
RadarBR — Auditoria de ocorrências gravadas na cidade errada.

Antes da verificação de citação (commit 4de1971), a busca de uma cidade no Google News gravava matérias de
outros lugares na cidade da busca. Este script lista as ocorrências cujo texto:
  - NÃO cita a cidade em que estão (nem um bairro dela), e
  - cita outro município (nome próprio, com maiúscula)  -> sugestão "mover"
    ou só outro estado ("em MT", "Sul de Minas")       -> sugestão "apagar".
Sem evidência de outro lugar a ocorrência fica (portais locais nem sempre repetem o nome da cidade).

Uso:
  python scripts/audit_city_attribution.py                 # só gera o CSV (nada é alterado)
  python scripts/audit_city_attribution.py --csv saida.csv
  python scripts/audit_city_attribution.py --apply saida.csv   # aplica a lista (salva backup em backups/)
"""

from __future__ import annotations

import argparse
import csv
import re
import sys
from pathlib import Path
from typing import Any

import json
import urllib.parse
from datetime import datetime, timezone

from ingest_worker import build_dedup_fingerprint, text_mentions_city
from radarbr_lib import (
    ROOT_DIR,
    LayeredGeocoder,
    SupabaseClient,
    deterministic_jitter,
    get_env,
    load_local_dev_vars,
    normalize_text,
)

UF_NAMES = {
    "AC": "Acre", "AL": "Alagoas", "AM": "Amazonas", "AP": "Amapá", "BA": "Bahia", "CE": "Ceará",
    "DF": "Distrito Federal", "ES": "Espírito Santo", "GO": "Goiás", "MA": "Maranhão", "MG": "Minas Gerais",
    "MS": "Mato Grosso do Sul", "MT": "Mato Grosso", "PA": "Pará", "PB": "Paraíba", "PE": "Pernambuco",
    "PI": "Piauí", "PR": "Paraná", "RJ": "Rio de Janeiro", "RN": "Rio Grande do Norte", "RO": "Rondônia",
    "RR": "Roraima", "RS": "Rio Grande do Sul", "SC": "Santa Catarina", "SE": "Sergipe", "SP": "São Paulo",
    "TO": "Tocantins",
}
# Regiões citadas no noticiário que identificam o estado
STATE_REGIONS = {
    "Sul de Minas": "MG", "Triângulo Mineiro": "MG", "Zona da Mata mineira": "MG", "Norte de Minas": "MG",
    "Vale do Itajaí": "SC", "Oeste Paulista": "SP", "Baixada Santista": "SP", "Baixada Fluminense": "RJ",
    "Recôncavo Baiano": "BA", "Vale do Paraíba": "SP", "Litoral Norte paulista": "SP", "Serra Gaúcha": "RS", "Agreste pernambucano": "PE", "Sertão pernambucano": "PE",
}
# Nomes de cidade que são palavras comuns: sozinhos não provam que a matéria é de lá
WEAK_CITY_NAMES = {
    "natal", "vitoria", "palmas", "bonito", "esperanca", "aurora", "liberdade", "paraiso", "gloria", "serra",
    "salto", "formosa", "alvorada", "paulista", "trindade", "passos", "santos", "franca", "patos", "barreiras",
    "cruz", "central", "independencia", "uniao", "progresso", "porto", "santa maria", "sao jose", "campinas",
    "estrela", "triunfo", "vista alegre", "boa vista", "lagoa", "lajes", "brasil", "fortaleza",
    "feliz natal", "registro", "mata", "paranaiba", "planalto", "pinhal", "colina", "ribeirao", "cachoeira", "rio negro",
}
# Município com nome de estado (Paraná-RN, Mato Grosso-PB, Tocantins-MG, Amazonas...) não prova nada
STATE_NAME_NORMS = {normalize_text(n) for n in UF_NAMES.values()}


# "Cidade Monções", "Jardim das Vertentes", "Alto Tietê", "Rodovia Raposo Tavares": bairro/região/via, não município
PLACE_PREFIX = re.compile(
    r"(?:Jardim|Vila|Parque|Cidade|Bairro|Conjunto|Residencial|Loteamento|Alto|Baixo|Vale|Rio|Rua|Avenida|Av\.|"
    r"Rodovia|Estrada|Praça|Largo|Morro|Ponte|Lagoa|Distrito|Setor|Núcleo|Chácara|Sítio|Fazenda|Escola|Hospital|"
    r"Terminal|Estação|Shopping|Igreja|Paróquia)\s+(?:d[aeo]s?\s+)?$",
    re.I,
)


def is_weak_city_name(norm: str) -> bool:
    return norm in WEAK_CITY_NAMES or any(f" {norm} " in f" {st} " for st in STATE_NAME_NORMS)


def is_inmet_alert(o: dict[str, Any]) -> bool:
    """Avisos do INMET são gravados de propósito em todas as cidades da área do aviso."""
    return "(INMET)" in (o.get("titulo") or "") or "inmet.gov.br" in (o.get("link_principal") or "")


def other_city_cited(title: str, text: str, current: dict[str, Any], cities: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Município (diferente do atual) escrito como nome próprio no título/resumo; o de nome mais longo vence."""
    best = None
    norm_text = f" {normalize_text(text)} "
    for c in cities:
        if f" {c['_norm']} " not in norm_text:  # filtro rápido antes da regex com maiúscula
            continue
        if c["slug"] == current["slug"]:
            continue
        name = c["nome"]
        norm = c["_norm"]
        if len(norm) < 4 or is_weak_city_name(norm):
            continue
        found = False
        for m in re.finditer(rf"(?<![\wÀ-ÿ'’]){re.escape(name)}(?![\wÀ-ÿ'’])", text):
            if not PLACE_PREFIX.search(text[max(0, m.start() - 25): m.start()]):
                found = True
                break
        if not found:
            continue
        if best is None or len(norm) > len(best["_norm"]):
            best = c
    return best


def other_state_cited(text: str, current_uf: str) -> str | None:
    for region, uf in STATE_REGIONS.items():
        if region.lower() in text.lower():
            if uf != current_uf:
                return uf
            # "Vale do Paraíba" não é a Paraíba: tira a região antes de procurar nomes de estado
            text = re.sub(re.escape(region), " ", text, flags=re.I)
    for uf, name in UF_NAMES.items():
        if uf == current_uf:
            continue
        # Nome do estado (São Paulo / Rio de Janeiro também são cidades: ficam para a busca de cidade)
        if uf not in ("SP", "RJ") and re.search(rf"(?<![\wÀ-ÿ]){re.escape(name)}(?![\wÀ-ÿ])", text):
            return uf
        # Sigla como sigla: "em MT", "- MT", "/MT", "(MT)"
        if re.search(rf"(?:\b(?:em|no|na|do|da|de)\s+|[-/(]\s*){uf}\b", text):
            return uf
    return None


def _title_key(titulo: str) -> str:
    return normalize_text(titulo or "")[:80]


def apply_cleanup(sb: SupabaseClient, csv_path: Path) -> int:
    """Aplica a lista: move (ou funde com a mesma matéria já existente no destino) e apaga.
    Antes, grava em backups/ todas as ocorrências e fontes afetadas, como estavam."""
    with csv_path.open(encoding="utf-8-sig") as f:
        plan = list(csv.DictReader(f, delimiter=";"))
    ids = [r["id"] for r in plan]
    occ: dict[str, dict[str, Any]] = {}
    sources: list[dict[str, Any]] = []
    for i in range(0, len(ids), 80):
        chunk = ",".join(urllib.parse.quote(x, safe="") for x in ids[i : i + 80])
        for o in sb.get_all(f"/rest/v1/occurrences?select=*&id=in.({chunk})", order="id"):
            occ[o["id"]] = o
        sources += sb.get_all(f"/rest/v1/occurrence_sources?select=*&occurrence_id=in.({chunk})", order="id")

    backup_dir = ROOT_DIR / "backups"
    backup_dir.mkdir(exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    backup = backup_dir / f"limpeza-cidades-{stamp}.json"
    backup.write_text(json.dumps({"plano": plan, "occurrences": list(occ.values()), "occurrence_sources": sources},
                                 ensure_ascii=False, default=str), encoding="utf-8")
    print(f"Backup: {backup} ({len(occ)} ocorrências, {len(sources)} fontes)")

    cities = {c["slug"]: c for c in sb.get_all("/rest/v1/cities?select=slug,nome,uf,lat,lng", order="slug")}
    sources_by_occ: dict[str, list[dict[str, Any]]] = {}
    for s in sources:
        sources_by_occ.setdefault(s["occurrence_id"], []).append(s)
    dest_titles: dict[str, dict[tuple[str, str], str]] = {}
    moved = merged = 0
    to_delete: list[str] = []
    for r in plan:
        o = occ.get(r["id"])
        if not o:
            continue
        if r["acao"] == "apagar":
            to_delete.append(o["id"])
            continue
        dest = r["destino"]
        if dest not in cities:
            continue
        if dest not in dest_titles:
            rows = sb.get_all(
                f"/rest/v1/occurrences?select=id,escopo,titulo&city_slug=eq.{urllib.parse.quote(dest)}", order="id"
            )
            dest_titles[dest] = {(x["escopo"], _title_key(x["titulo"])): x["id"] for x in rows}
        key = (o["escopo"], _title_key(o["titulo"]))
        existing = dest_titles[dest].get(key)
        if existing and existing != o["id"]:
            # A mesma matéria já existe no destino: junta as fontes nela e apaga a cópia
            extra = [{"occurrence_id": existing, "fonte": s.get("fonte") or "Fonte", "link": s["link"],
                      "origem": s.get("origem") or "midia", "publicado_em": s.get("publicado_em"),
                      "titulo": s.get("titulo")} for s in sources_by_occ.get(o["id"], []) if s.get("link")]
            if o.get("link_principal"):
                extra.append({"occurrence_id": existing, "fonte": (o.get("fonte_principal") or "Fonte")[:140],
                              "link": o["link_principal"][:600], "origem": o.get("origem") or "midia",
                              "publicado_em": o.get("data_hora_utc"), "titulo": (o.get("titulo") or "")[:280]})
            if extra:
                sb.upsert("occurrence_sources", "occurrence_id,link", extra, ignore_duplicates=True)
            to_delete.append(o["id"])
            merged += 1
            continue
        c = cities[dest]
        dlat, dlng = deterministic_jitter(o["id"], 0.01)
        sb.patch(f"/rest/v1/occurrences?id=eq.{urllib.parse.quote(o['id'], safe='')}", {
            "city_slug": dest,
            "cidade_nome": c["nome"],
            "uf": c["uf"],
            "bairro": "",
            "lat": round(float(c["lat"]) + dlat, 6),
            "lng": round(float(c["lng"]) + dlng, 6),
            "precisao": "cidade",
            "geo_fonte": "manual",
            "dedup_fingerprint": build_dedup_fingerprint(
                dest, o["escopo"], o.get("data_local") or "", o.get("tipo") or "", "", o.get("titulo") or ""
            ),
        })
        dest_titles[dest][key] = o["id"]
        moved += 1

    for i in range(0, len(to_delete), 80):
        chunk = ",".join(urllib.parse.quote(x, safe="") for x in to_delete[i : i + 80])
        sb.request(f"/rest/v1/occurrences?id=in.({chunk})", method="DELETE", prefer="return=minimal")
    print(f"Movidas: {moved} | fundidas no destino: {merged} | apagadas: {len(to_delete) - merged}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Lista ocorrências gravadas na cidade errada (somente leitura).")
    parser.add_argument("--csv", default="auditoria_cidades.csv", help="Arquivo de saída.")
    parser.add_argument("--apply", default="", metavar="CSV", help="Aplica a lista revisada (move/funde/apaga).")
    args = parser.parse_args()

    dev_vars = load_local_dev_vars()
    sb = SupabaseClient(get_env("SUPABASE_URL", dev_vars), get_env("SUPABASE_SERVICE_ROLE_KEY", dev_vars))
    if args.apply:
        return apply_cleanup(sb, Path(args.apply))
    geocoder = LayeredGeocoder(sb, enable_osm=False, dry_run=True)
    cities = sb.get_all("/rest/v1/cities?select=slug,nome,uf,capital,populacao&ativa=eq.true", order="slug")
    for c in cities:
        c["_norm"] = normalize_text(c["nome"])
    by_slug = {c["slug"]: c for c in cities}
    occ = sb.get_all(
        "/rest/v1/occurrences?select=id,city_slug,escopo,tipo,data_local,titulo,resumo,link_principal"
        "&city_slug=not.is.null",
        order="id",
    )

    rows: list[dict[str, Any]] = []
    for o in occ:
        city = by_slug.get(o["city_slug"])
        if not city or is_inmet_alert(o):
            continue
        title = o.get("titulo") or ""
        text = f"{title} {o.get('resumo') or ''}"
        if text_mentions_city(text, city, geocoder.neighborhood_names(city["slug"])):
            continue
        other = other_city_cited(title, text, city, cities)
        if other:
            # Mover só com o estado confirmado (mesma UF ou UF do destino citada); senão é só "lugar errado"
            same_state = other["uf"] == city["uf"] or other_state_cited(text, city["uf"]) == other["uf"]
            if same_state:
                rows.append({**o, "acao": "mover", "destino": other["slug"], "motivo": f"cita {other['nome']}/{other['uf']}"})
            elif other_state_cited(text, city["uf"]):
                rows.append({**o, "acao": "apagar", "destino": "", "motivo": f"cita {other['nome']}/{other['uf']} e outro estado"})
            # Cidade homônima de outro estado sem o estado citado: evidência fraca, a ocorrência fica
            continue
        uf = other_state_cited(text, city["uf"])
        if uf:
            rows.append({**o, "acao": "apagar", "destino": "", "motivo": f"cita outro estado ({uf})"})

    out = Path(args.csv)
    with out.open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow(["id", "cidade_atual", "acao", "destino", "motivo", "escopo", "tipo", "data", "titulo", "link"])
        for r in sorted(rows, key=lambda r: (r["acao"], r["city_slug"], r.get("data_local") or "")):
            w.writerow([r["id"], r["city_slug"], r["acao"], r["destino"], r["motivo"], r["escopo"], r["tipo"],
                        r.get("data_local") or "", r["titulo"], r.get("link_principal") or ""])

    mover = sum(1 for r in rows if r["acao"] == "mover")
    print(f"Ocorrências analisadas: {len(occ)} | marcadas: {len(rows)} (mover {mover}, apagar {len(rows) - mover})")
    print(f"Lista: {out.resolve()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
