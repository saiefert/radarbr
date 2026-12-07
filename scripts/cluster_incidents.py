#!/usr/bin/env python3
"""
RadarBR — Agrupa matérias do mesmo caso em UMA ocorrência (com todas as fontes) — reversível.

Fluxo por bloco (mesma cidade + mesma camada + janela de dias, só onde chegou notícia nova):
  1. IncidentClusterer: LLM (Groq -> Gemini) agrupa o bloco; heurística conservadora se não houver LLM.
  2. Para cada grupo com 2+ ocorrências: escolhe a canônica (melhor localização, mais antiga), move as outras
     para `occurrence_sources` (fonte + título + link de cada matéria) e remove as duplicadas.
  3. Grava em `occurrence_merges` a linha removida inteira + suas fontes (permite --undo).

Uso:
  python scripts/cluster_incidents.py --cidade maringa-pr --dry-run
  python scripts/cluster_incidents.py                      # todas as cidades, só blocos com notícia nova (3h)
  python scripts/cluster_incidents.py --full --days 5      # revisa a janela inteira
  python scripts/cluster_incidents.py --undo <id_canonico> # desfaz as fusões de um caso
"""

from __future__ import annotations

import argparse
import sys
import urllib.parse
from datetime import datetime, timedelta, timezone
from typing import Any

from incident_clustering import MAX_BLOCK_ITEMS, IncidentClusterer, choose_canonical, majority_tipo
from radarbr_lib import (
    LLMClassifier,
    SupabaseClient,
    get_env,
    load_cached_cities,
    load_cached_sourced_city_slugs,
    load_local_dev_vars,
    load_run_budget,
)

ESCOPOS = ("crime", "transito", "evento", "servicos", "clima")
CITY_BATCH_SIZE = 15


def _q(v: str) -> str:
    return urllib.parse.quote(v, safe="")


_CLUSTER_SELECT = (
    "id,city_slug,escopo,esfera,tipo,titulo,resumo,data_hora_utc,data_local,hora_local,"
    "data_fim_local,hora_fim_local,cidade_nome,uf,local_nome,bairro,endereco,lat,lng,"
    "precisao,geo_fonte,origem,gratuito,gravidade,fonte_principal,link_principal,dedup_fingerprint,created_at"
)


def _discover_active_pairs(sb: SupabaseClient, since_utc: str, new_since_utc: str) -> set[tuple[str, str]] | None:
    """Descobre quais (city_slug, escopo) receberam novidades desde new_since_utc.
    Retorna None se o banco ainda não tiver o índice `idx_occ_created_at_recent` (timeout 57014)."""
    try:
        recent = sb.get_all(
            f"/rest/v1/occurrences?select=id,city_slug,escopo&created_at=gte.{_q(new_since_utc)}"
            f"&data_hora_utc=gte.{_q(since_utc)}&city_slug=not.is.null"
            f"&escopo=in.({','.join(ESCOPOS)})&origem=not.in.(alerta_inmet,concessionaria)",
            order="id",
        )
    except RuntimeError as exc:
        if "57014" in str(exc) or "statement timeout" in str(exc).lower():
            return None
        raise
    return {
        (str(r["city_slug"]), str(r["escopo"])) for r in recent if r.get("city_slug") and r.get("escopo") in ESCOPOS
    }


def _fetch_window_for_cities(
    sb: SupabaseClient,
    since_utc: str,
    city_slugs: list[str],
    escopos: tuple[str, ...] = ESCOPOS,
) -> list[dict[str, Any]]:
    """Carrega a janela por lotes de cidades usando o índice `idx_occ_city_escopo_dt` (evita sequential scan e timeout)."""
    rows: list[dict[str, Any]] = []
    escopo_csv = ",".join(escopos)
    for i in range(0, len(city_slugs), CITY_BATCH_SIZE):
        batch = city_slugs[i : i + CITY_BATCH_SIZE]
        if len(batch) == 1:
            city_filter = f"&city_slug=eq.{_q(batch[0])}"
        else:
            city_filter = f"&city_slug=in.({','.join(_q(s) for s in batch)})"
        chunk = sb.get_all(
            f"/rest/v1/occurrences?select={_CLUSTER_SELECT}&data_hora_utc=gte.{_q(since_utc)}{city_filter}"
            f"&escopo=in.({escopo_csv})&origem=not.in.(alerta_inmet,concessionaria)",
            order="id",
        )
        rows.extend(chunk)
    return rows


def load_window(
    sb: SupabaseClient,
    days: int,
    cidade: str,
    new_since_utc: str | None = None,
    attach_titles: bool = False,
) -> list[dict[str, Any]]:
    since = (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")
    active_pairs: set[tuple[str, str]] | None = None
    if cidade:
        target_cities = [cidade]
        target_escopos = ESCOPOS
    else:
        if new_since_utc:
            active_pairs = _discover_active_pairs(sb, since, new_since_utc)
            if active_pairs is not None:
                if not active_pairs:
                    return []
                target_cities = sorted({slug for slug, _ in active_pairs})
                target_escopos = tuple(sorted({esc for _, esc in active_pairs}))
            else:
                target_cities = sorted(load_cached_sourced_city_slugs(sb))
                target_escopos = ESCOPOS
        else:
            target_cities = sorted(load_cached_sourced_city_slugs(sb))
            target_escopos = ESCOPOS

    if not target_cities:
        return []

    rows = _fetch_window_for_cities(sb, since, target_cities, target_escopos)
    rows = [r for r in rows if r.get("origem") not in ("alerta_inmet", "concessionaria")]
    if active_pairs is not None:
        rows = [r for r in rows if (r.get("city_slug"), r.get("escopo")) in active_pairs]
    rows.sort(key=lambda r: (str(r.get("data_hora_utc") or ""), str(r.get("id") or "")))
    if attach_titles:
        attach_alternative_titles(sb, rows)
    return rows


# Campos que só existem em memória (pistas para a LLM): não são colunas de occurrences
TRANSIENT_KEYS = ("titulos_alternativos",)


def db_row(row: dict[str, Any]) -> dict[str, Any]:
    """A linha sem os campos de memória, pronta para gravar (ou guardar no snapshot da fusão)."""
    return {k: v for k, v in row.items() if k not in TRANSIENT_KEYS}


def attach_alternative_titles(sb: SupabaseClient, rows: list[dict[str, Any]]) -> None:
    """Casos já agrupados levam as manchetes das outras fontes (até 3) como pista para a LLM."""
    ids = [r["id"] for r in rows]
    titles: dict[str, list[str]] = {}
    for i in range(0, len(ids), 80):
        chunk = ",".join(_q(x) for x in ids[i : i + 80])
        try:
            srcs = (
                sb.get(
                    f"/rest/v1/occurrence_sources?select=occurrence_id,titulo&occurrence_id=in.({chunk})&titulo=not.is.null&limit=2000"
                )
                or []
            )
        except Exception:
            srcs = []
        for s in srcs:
            if s.get("titulo"):
                titles.setdefault(s["occurrence_id"], []).append(s["titulo"])
    for r in rows:
        own = (r.get("titulo") or "").strip().lower()
        alts = [t for t in dict.fromkeys(titles.get(r["id"], [])) if t.strip().lower() != own]
        r["titulos_alternativos"] = alts[:3]


def build_blocks(rows: list[dict[str, Any]], new_since: str | None) -> list[tuple[str, str, list[dict[str, Any]]]]:
    by_key: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for r in rows:
        by_key.setdefault((r["city_slug"], r["escopo"]), []).append(r)
    blocks = []
    for (slug, escopo), items in sorted(by_key.items()):
        if len(items) < 2:
            continue
        if new_since and not any(str(r.get("created_at") or "") >= new_since for r in items):
            continue  # nada novo neste bloco desde a última rodada: não gasta LLM
        # Blocos grandes (capitais) em fatias por tempo, com sobreposição para não cortar um caso ao meio
        step = MAX_BLOCK_ITEMS - 15
        for start in range(0, len(items), step):
            part = items[start : start + MAX_BLOCK_ITEMS]
            if len(part) >= 2:
                blocks.append((slug, escopo, part))
            if start + MAX_BLOCK_ITEMS >= len(items):
                break
    return blocks


def merge_group(sb: SupabaseClient, group_rows: list[dict[str, Any]], metodo: str, motivo: str) -> tuple[str, int]:
    """Funde o grupo na ocorrência canônica. Retorna (id_canonico, quantidade_fundida)."""
    canon = group_rows[choose_canonical(group_rows)]
    others = [r for r in group_rows if r["id"] != canon["id"]]
    ids_csv = ",".join(_q(r["id"]) for r in others)
    old_sources = sb.get(f"/rest/v1/occurrence_sources?select=*&occurrence_id=in.({ids_csv})&limit=2000") or []
    src_by_occ: dict[str, list[dict[str, Any]]] = {}
    for s in old_sources:
        src_by_occ.setdefault(s["occurrence_id"], []).append(s)

    new_sources: list[dict[str, Any]] = []
    audits: list[dict[str, Any]] = []
    for r in others:
        if r.get("link_principal") and r["link_principal"] != canon.get("link_principal"):
            new_sources.append(
                {
                    "occurrence_id": canon["id"],
                    "fonte": (r.get("fonte_principal") or "")[:140] or "Fonte",
                    "link": r["link_principal"][:600],
                    "origem": r.get("origem") or "midia",
                    "publicado_em": r.get("data_hora_utc"),
                    "titulo": (r.get("titulo") or "")[:280],
                }
            )
        for s in src_by_occ.get(r["id"], []):
            if s.get("link") and s["link"] != canon.get("link_principal"):
                new_sources.append(
                    {
                        "occurrence_id": canon["id"],
                        "fonte": s.get("fonte") or "Fonte",
                        "link": s["link"],
                        "origem": s.get("origem") or "midia",
                        "publicado_em": s.get("publicado_em"),
                        "titulo": s.get("titulo") or (r.get("titulo") or "")[:280],
                    }
                )
        # O CHECK da tabela só aceita llm/heuristica/manual; a variante ("llm-pares") vai no motivo
        metodo_db = (
            "llm" if metodo.startswith("llm") else metodo if metodo in ("heuristica", "manual") else "heuristica"
        )
        detalhe = f"[{metodo}] " if metodo != metodo_db else ""
        audits.append(
            {
                "canonical_id": canon["id"],
                "merged_id": r["id"],
                "metodo": metodo_db,
                "confianca": None,
                "motivo": (detalhe + (motivo or ""))[:300],
                "snapshot_json": {"occurrence": db_row(r), "sources": src_by_occ.get(r["id"], [])},
            }
        )

    # 1) auditoria primeiro (se algo falhar depois, nada se perde); 2) fontes; 3) remove duplicadas
    sb.post("/rest/v1/occurrence_merges", audits, prefer="return=minimal")
    if new_sources:
        sb.upsert("occurrence_sources", "occurrence_id,link", new_sources, ignore_duplicates=True)
    patch: dict[str, Any] = {}
    tipo = majority_tipo(group_rows, canon.get("tipo") or "")
    if tipo and tipo != canon.get("tipo"):
        patch["tipo"] = tipo
    if not canon.get("resumo"):
        best = max((r.get("resumo") or "" for r in others), key=len, default="")
        if best:
            patch["resumo"] = best[:1000]
    if patch:
        sb.patch(f"/rest/v1/occurrences?id=eq.{_q(canon['id'])}", patch)
    sb.request(f"/rest/v1/occurrences?id=in.({ids_csv})", method="DELETE")
    return canon["id"], len(others)


def undo(sb: SupabaseClient, canonical_id: str) -> int:
    audits = sb.get(f"/rest/v1/occurrence_merges?select=*&canonical_id=eq.{_q(canonical_id)}&order=id.asc") or []
    if not audits:
        print(f"Nenhuma fusão registrada para {canonical_id}.")
        return 0
    # Snapshots antigos guardaram também os campos de memória: sem filtrar, o upsert dá PGRST204
    restored_rows = [db_row(a["snapshot_json"]["occurrence"]) for a in audits]
    restored_sources = [s for a in audits for s in (a["snapshot_json"].get("sources") or [])]
    moved_links = {r.get("link_principal") for r in restored_rows} | {s.get("link") for s in restored_sources}
    sb.upsert("occurrences", "id", restored_rows)
    if restored_sources:
        clean = [{k: v for k, v in s.items() if k != "id"} for s in restored_sources]
        sb.upsert("occurrence_sources", "occurrence_id,link", clean, ignore_duplicates=True)
    for link in moved_links:
        if link:
            sb.request(
                f"/rest/v1/occurrence_sources?occurrence_id=eq.{_q(canonical_id)}&link=eq.{_q(link)}", method="DELETE"
            )
    sb.request(f"/rest/v1/occurrence_merges?canonical_id=eq.{_q(canonical_id)}", method="DELETE")
    print(f"Desfeito: {len(restored_rows)} ocorrências restauradas a partir de {canonical_id}.")
    return len(restored_rows)


def main() -> int:
    parser = argparse.ArgumentParser(description="RadarBR — Agrupa matérias do mesmo caso (reversível).")
    parser.add_argument("--cidade", default="", help="Slug da cidade (vazio = todas).")
    parser.add_argument("--days", type=int, default=4, help="Janela de ocorrências consideradas.")
    parser.add_argument("--new-hours", type=int, default=3, help="Só blocos com ocorrência criada nas últimas N horas.")
    parser.add_argument("--full", action="store_true", help="Ignora --new-hours e revisa todos os blocos da janela.")
    parser.add_argument("--no-llm", action="store_true", help="Usa só a heurística conservadora.")
    parser.add_argument("--dry-run", action="store_true", help="Mostra os grupos sem alterar o banco.")
    parser.add_argument("--undo", default="", help="Desfaz as fusões do caso com este id canônico.")
    parser.add_argument("--worker-name", default="local-agrupamento")
    args = parser.parse_args()

    dev_vars = load_local_dev_vars()
    sb_url, sb_key = get_env("SUPABASE_URL", dev_vars), get_env("SUPABASE_SERVICE_ROLE_KEY", dev_vars)
    if not sb_url or not sb_key:
        print("Erro: defina SUPABASE_URL e SUPABASE_SERVICE_ROLE_KEY.", file=sys.stderr)
        return 1
    sb = SupabaseClient(sb_url, sb_key)
    if args.undo:
        undo(sb, args.undo.strip())
        return 0

    classifier = (
        None
        if args.no_llm
        else LLMClassifier(
            get_env("GROQ_API_KEY", dev_vars),
            get_env("GEMINI_API_KEY", dev_vars),
            cf_account_id=get_env("CLOUDFLARE_ACCOUNT_ID", dev_vars),
            cf_api_token=get_env("CLOUDFLARE_API_TOKEN", dev_vars),
        )
    )
    if classifier is not None:
        # Rodada horária: fatia "agrupamento" do orçamento diário; --full (backfill) e --cidade contam como manual
        budget = load_run_budget(
            None if args.dry_run else sb, "manual" if (args.full or args.cidade) else "agrupamento", 1, dev_vars
        )
        classifier.apply_budget(budget)
        if budget:
            print(budget.describe())
    clusterer = IncidentClusterer(classifier)
    new_since_dt = None if args.full else (datetime.now(timezone.utc) - timedelta(hours=args.new_hours))
    new_since = new_since_dt.isoformat() if new_since_dt else None
    new_since_utc = new_since_dt.strftime("%Y-%m-%dT%H:%M:%SZ") if new_since_dt else None
    rows = load_window(sb, max(1, args.days), args.cidade.strip().lower(), new_since_utc=new_since_utc)
    blocks = build_blocks(rows, new_since)
    if blocks:
        # Só busca títulos alternativos das ocorrências que realmente entraram em blocos (2+ itens)
        block_rows_by_id = {r["id"]: r for _, _, items in blocks for r in items}
        attach_alternative_titles(sb, list(block_rows_by_id.values()))
    all_cities = load_cached_cities(sb) if blocks else []
    needed_slugs = {b[0] for b in blocks}
    cities = {c["slug"]: c for c in all_cities if c.get("slug") in needed_slugs}

    print(
        f"Ocorrências na janela: {len(rows)} | blocos a revisar: {len(blocks)} | "
        f"modo: {'LLM' if classifier and classifier.enabled else 'heurística'} | dry_run={args.dry_run}"
    )
    merged_total = 0
    already: set[str] = set()  # fatias sobrepostas: uma ocorrência já fundida não entra de novo
    for slug, escopo, items in blocks:
        items = [r for r in items if r["id"] not in already]
        if len(items) < 2:
            continue
        city = cities.get(slug) or {"nome": slug, "uf": ""}
        label = f"{city['nome']} - {city.get('uf', '')}"
        if args.full:
            groups, metodo, motivos = clusterer.group(items, escopo, label, city["nome"], mode="full")
        else:
            # Rodada horária: só as notícias NOVAS geram perguntas à LLM (custo acompanha o que chegou)
            focus = {i for i, r in enumerate(items) if new_since and str(r.get("created_at") or "") >= new_since}
            groups, metodo, motivos = clusterer.group(items, escopo, label, city["nome"], mode="pares", focus=focus)
        multi = [g for g in groups if len(g) > 1]
        for gi, g in enumerate(multi):
            group_rows = [items[i] for i in g]
            motivo = motivos[gi] if gi < len(motivos) else ""
            canon = group_rows[choose_canonical(group_rows)]
            print(f"  [{metodo}] {slug}/{escopo}: {len(g)} matérias -> 1 caso | {canon['titulo'][:80]}")
            for r in group_rows:
                if r["id"] != canon["id"]:
                    print(f"      + {(r.get('fonte_principal') or '')[:22]:22} {r['titulo'][:80]}")
            if not args.dry_run:
                _, n = merge_group(sb, group_rows, metodo, motivo)
                merged_total += n
            else:
                merged_total += len(g) - 1
            already.update(r["id"] for r in group_rows if r["id"] != canon["id"])

    tokens = classifier.tokens_total if classifier else 0
    print(
        f"Concluído | ocorrências fundidas: {merged_total} | blocos LLM: {clusterer.llm_blocks} | "
        f"heurística: {clusterer.heuristic_blocks} | violações: {clusterer.violations} | tokens: {tokens} | "
        f"pares verificados: {clusterer.pairs_checked} (falhas: {clusterer.pair_call_failures})"
    )
    if classifier and classifier.errors:
        print("  Falhas de IA:", ", ".join(sorted(set(classifier.errors))[:12]))
    if not args.dry_run:
        try:
            run = {
                "worker_name": args.worker_name,
                "regiao": args.cidade or "brasil",
                "escopo": "mixed",
                "status": "ok",
                "finished_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "itens_lidos": len(rows),
                "itens_llm": clusterer.llm_blocks,
                "novos": 0,
                "duplicados": merged_total,
                "tokens_groq": classifier.tokens_groq if classifier else 0,
                "tokens_gemini": classifier.tokens_gemini if classifier else 0,
            }
            try:
                sb.post(
                    "/rest/v1/ingestion_runs",
                    {**run, "tokens_workers_ai": classifier.tokens_workers_ai if classifier else 0},
                    prefer="return=minimal",
                )
            except RuntimeError as exc:
                if "tokens_workers_ai" not in str(exc):
                    raise
                sb.post("/rest/v1/ingestion_runs", run, prefer="return=minimal")  # banco sem a coluna nova
        except Exception:
            pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
