#!/usr/bin/env python3
"""
RadarBR — Seed das 27 Capitais do Brasil + Maringá (PR) e fontes iniciais de coleta.

Popula as tabelas `public.cities` e `public.sources` no Supabase privado:
  - 28 cidades (27 capitais + Maringá) com centro, zoom, região, fuso horário e bbox_json
  - Fontes por cidade:
      1. Crimes locais (Google News RSS filtrado 24h)
      2. Polícia Civil / Polícia Militar estadual (Google News RSS 48h)
      3. Acidentes de trânsito (Google News RSS 48h)
      4. Cultura, Esportes & Eventos (Google News RSS 7d)
      5. Energia & Água — cortes e desligamentos (Google News RSS 3d)        [Entrega C]
      6. Obras & Interdições — ruas fechadas, desvios, recape (Google News RSS 3d) [Entrega C]
      7. Defesa Civil & Clima — temporal, alagamento, deslizamento (Google News RSS 2d) [Entrega C]
      8. Concessionárias por UF (data/concessionarias.json: Copel, Sanepar, Sabesp, Enel, CPFL, Light...) [Entrega C]
      9. Portais locais curados + jornais de bairro também consultados para Serviços e Clima       [Entrega C]
  - Fontes RSS diretas selecionadas (Campo Grande News, GMC Online)
  - Editorias do g1 (estaduais + regionais das afiliadas): --g1
  - Fontes nacionais (city_slug=NULL): Polícia Federal (PF) e PRF

Uso:
  python scripts/seed_cities_and_sources.py --dry-run
  python scripts/seed_cities_and_sources.py
  python scripts/seed_cities_and_sources.py --only-activate campo-grande-ms,maringa-pr
  python scripts/seed_cities_and_sources.py --g1 [--ativar]
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import urllib.parse
from typing import Any

from radarbr_lib import ROOT_DIR, SupabaseClient, get_env, load_local_dev_vars, normalize_text

CURATED_SOURCES_FILE = ROOT_DIR / "data" / "fontes_curadas.json"


def load_curated_sources() -> dict[str, dict[str, Any]]:
    if not CURATED_SOURCES_FILE.exists():
        return {}
    data = json.loads(CURATED_SOURCES_FILE.read_text(encoding="utf-8"))
    return data.get("cidades") or {}


def chunk_list(items: list[str], size: int) -> list[list[str]]:
    return [items[i : i + size] for i in range(0, len(items), size)]


UTILITIES_FILE = ROOT_DIR / "data" / "concessionarias.json"


def load_utilities() -> dict[str, Any]:
    if not UTILITIES_FILE.exists():
        return {}
    return json.loads(UTILITIES_FILE.read_text(encoding="utf-8"))


def utilities_for_city(slug: str, uf: str, utilities: dict[str, Any]) -> list[str]:
    """Concessionárias de energia + água da cidade. `por_cidade` SUBSTITUI a lista da UF naquela categoria
    (ex.: Campo Grande é atendida pela Águas Guariroba, não pela Sanesul)."""
    base = (utilities.get("uf") or {}).get(uf.upper()) or {}
    override = (utilities.get("por_cidade") or {}).get(slug) or {}
    names: list[str] = []
    for cat in ("energia", "agua"):
        for n in override.get(cat) or base.get(cat) or []:
            if n and n not in names:
                names.append(n)
    return names


def _or_terms(names: list[str]) -> str:
    return " OR ".join(f'"{n}"' if " " in n else n for n in names)


SERVICOS_TERMS = (
    'desligamento OR "falta de energia" OR "sem energia" OR "falta de luz" OR "falta de água" OR "sem água" '
    'OR interdição OR "rua interditada" OR desvio OR recapeamento OR "tapa-buraco" OR "coleta de lixo"'
)
CLIMA_TERMS = '"Defesa Civil" OR temporal OR alagamento OR granizo OR vendaval OR deslizamento OR "alerta de chuva" OR "onda de calor"'


def build_utility_source(c: dict[str, Any], utilities: dict[str, Any]) -> dict[str, Any] | None:
    """Desligamentos programados e falta d'água noticiados pelos portais citando a concessionária (Copel, Sabesp...)."""
    names = utilities_for_city(c["slug"], c["uf"], utilities)
    if not names:
        return None
    place = c.get("query_place") or f'"{c["nome"]}"'
    q = (
        f"{place} ({_or_terms(names)}) "
        '(desligamento OR "desligamento programado" OR "falta de energia" OR "sem energia" OR "falta de água" '
        'OR "sem água" OR manutenção OR interrupção OR abastecimento) when:3d'
    )
    return {
        "city_slug": c["slug"],
        "nome": f"Concessionárias (Energia & Água) — {c['nome']}/{c['uf']}",
        "escopo": "energia",
        "tipo_coleta": "gnews_rss",
        "url": gnews_rss_url(q),
        "config_json": {
            "target_escopo": "servicos",
            "esfera": "municipal",
            "origem": "midia",
            "concessionarias": names,
        },
        "ativa": True,
    }


def build_curated_sources_for_city(c: dict[str, Any], curated: dict[str, Any]) -> list[dict[str, Any]]:
    slug = c["slug"]
    nome = c["nome"]
    uf = c["uf"]
    out: list[dict[str, Any]] = []

    gerais = [d.strip().lower() for d in (curated.get("portais_gerais") or []) if d.strip()]
    for idx, group in enumerate(chunk_list(gerais, 5), start=1):
        site_expr = " OR ".join(f"site:{d}" for d in group)
        q = f"({site_expr}) (crime OR homicídio OR assalto OR roubo OR furto OR tráfico OR prisão OR polícia OR acidente OR atropelamento OR colisão) when:2d"
        out.append(
            {
                "city_slug": slug,
                "nome": f"Portais Locais #{idx} — {nome}/{uf}",
                "escopo": "local",
                "tipo_coleta": "gnews_rss",
                "url": gnews_rss_url(q),
                "config_json": {"target_escopo": "mixed", "esfera": "municipal", "origem": "midia", "domains": group},
                "ativa": True,
            }
        )

    pol_bairros = [d.strip().lower() for d in (curated.get("policiais_e_bairros") or []) if d.strip()]
    for idx, group in enumerate(chunk_list(pol_bairros, 5), start=1):
        site_expr = " OR ".join(f"site:{d}" for d in group)
        q = f"({site_expr}) when:3d"
        out.append(
            {
                "city_slug": slug,
                "nome": f"Polícia & Bairros #{idx} — {nome}/{uf}",
                "escopo": "local",
                "tipo_coleta": "gnews_rss",
                "url": gnews_rss_url(q),
                "config_json": {"target_escopo": "mixed", "esfera": "municipal", "origem": "midia", "domains": group},
                "ativa": True,
            }
        )

    # Entrega C — os mesmos portais locais (ex.: GMC Maringá, Campo Grande News) e jornais de bairro
    # noticiam desligamentos, falta d'água, obras e alertas da Defesa Civil.
    for idx, group in enumerate(chunk_list(gerais + pol_bairros, 5), start=1):
        site_expr = " OR ".join(f"site:{d}" for d in group)
        out.append(
            {
                "city_slug": slug,
                "nome": f"Portais Locais Serviços #{idx} — {nome}/{uf}",
                "escopo": "obras",
                "tipo_coleta": "gnews_rss",
                "url": gnews_rss_url(f"({site_expr}) ({SERVICOS_TERMS}) when:3d"),
                "config_json": {
                    "target_escopo": "servicos",
                    "esfera": "municipal",
                    "origem": "midia",
                    "domains": group,
                },
                "ativa": True,
            }
        )
    for idx, group in enumerate(chunk_list(gerais, 5), start=1):
        site_expr = " OR ".join(f"site:{d}" for d in group)
        out.append(
            {
                "city_slug": slug,
                "nome": f"Portais Locais Clima #{idx} — {nome}/{uf}",
                "escopo": "defesa_civil",
                "tipo_coleta": "gnews_rss",
                "url": gnews_rss_url(f"({site_expr}) ({CLIMA_TERMS}) when:2d"),
                "config_json": {"target_escopo": "clima", "esfera": "municipal", "origem": "midia", "domains": group},
                "ativa": True,
            }
        )

    agendas = [d.strip().lower() for d in (curated.get("prefeitura_e_agenda") or []) if d.strip()]
    if agendas:
        site_expr = " OR ".join(f"site:{d}" for d in agendas[:5])
        q = f"({site_expr}) (evento OR show OR festival OR corrida OR teatro OR feira OR exposição OR programação OR gratuito) when:7d"
        out.append(
            {
                "city_slug": slug,
                "nome": f"Prefeitura & Agenda — {nome}/{uf}",
                "escopo": "prefeitura",
                "tipo_coleta": "gnews_rss",
                "url": gnews_rss_url(q),
                "config_json": {
                    "target_escopo": "evento",
                    "esfera": "municipal",
                    "origem": "agenda_oficial",
                    "domains": agendas[:5],
                },
                "ativa": True,
            }
        )

    for rss in curated.get("rss_diretos") or []:
        url = str(rss.get("url") or "").strip()
        if not url.startswith("http"):
            continue
        out.append(
            {
                "city_slug": slug,
                "nome": str(rss.get("nome") or f"RSS Local — {nome}/{uf}")[:140],
                "escopo": str(rss.get("escopo") or "local"),
                "tipo_coleta": "rss",
                "url": url,
                # Ligado à própria cidade, como os jornais locais do Guia de Mídia: a matéria que cita outro
                # município ("acidente entre Cassilândia e Paranaíba" no O Estado Online) não fica na cidade do feed
                "config_json": {
                    "target_escopo": str(rss.get("target_escopo") or "mixed"),
                    "esfera": "municipal",
                    "origem": "midia",
                    "cidades": [slug],
                },
                "ativa": True,
            }
        )

    return out


def _bbox(lat: float, lng: float, delta: float = 0.35) -> dict[str, float]:
    return {
        "min_lat": round(lat - delta, 4),
        "max_lat": round(lat + delta, 4),
        "min_lng": round(lng - delta, 4),
        "max_lng": round(lng + delta, 4),
    }


# 27 capitais brasileiras + Maringá (PR)
CITIES_CATALOG: list[dict[str, Any]] = [
    # --- NORTE (7) ---
    {
        "slug": "belem-pa",
        "nome": "Belém",
        "uf": "PA",
        "regiao": "norte",
        "capital": True,
        "lat": -1.4558,
        "lng": -48.5044,
        "zoom": 12,
        "timezone": "America/Belem",
        "pc": "PCPA",
        "pm": "PMPA",
        "g1": "https://g1.globo.com/rss/g1/pa/para/",
    },
    {
        "slug": "boa-vista-rr",
        "nome": "Boa Vista",
        "uf": "RR",
        "regiao": "norte",
        "capital": True,
        "lat": 2.8235,
        "lng": -60.6758,
        "zoom": 12,
        "timezone": "America/Boa_Vista",
        "pc": "PCRR",
        "pm": "PMRR",
        "g1": "https://g1.globo.com/rss/g1/rr/roraima/",
    },
    {
        "slug": "macapa-ap",
        "nome": "Macapá",
        "uf": "AP",
        "regiao": "norte",
        "capital": True,
        "lat": 0.0349,
        "lng": -51.0694,
        "zoom": 12,
        "timezone": "America/Belem",
        "pc": "PCAP",
        "pm": "PMAP",
        "g1": "https://g1.globo.com/rss/g1/ap/amapa/",
    },
    {
        "slug": "manaus-am",
        "nome": "Manaus",
        "uf": "AM",
        "regiao": "norte",
        "capital": True,
        "lat": -3.1190,
        "lng": -60.0217,
        "zoom": 12,
        "timezone": "America/Manaus",
        "pc": "PCAM",
        "pm": "PMAM",
        "g1": "https://g1.globo.com/rss/g1/am/amazonas/",
    },
    {
        "slug": "palmas-to",
        "nome": "Palmas",
        "uf": "TO",
        "regiao": "norte",
        "capital": True,
        "lat": -10.1840,
        "lng": -48.3336,
        "zoom": 12,
        "timezone": "America/Araguaina",
        "pc": "PCTO",
        "pm": "PMTO",
        "g1": "https://g1.globo.com/rss/g1/to/tocantins/",
    },
    {
        "slug": "porto-velho-ro",
        "nome": "Porto Velho",
        "uf": "RO",
        "regiao": "norte",
        "capital": True,
        "lat": -8.7619,
        "lng": -63.9039,
        "zoom": 12,
        "timezone": "America/Porto_Velho",
        "pc": "PCRO",
        "pm": "PMRO",
        "g1": "https://g1.globo.com/rss/g1/ro/rondonia/",
    },
    {
        "slug": "rio-branco-ac",
        "nome": "Rio Branco",
        "uf": "AC",
        "regiao": "norte",
        "capital": True,
        "lat": -9.9754,
        "lng": -67.8249,
        "zoom": 12,
        "timezone": "America/Rio_Branco",
        "pc": "PCAC",
        "pm": "PMAC",
        "g1": "https://g1.globo.com/rss/g1/ac/acre/",
    },
    # --- NORDESTE (9) ---
    {
        "slug": "aracaju-se",
        "nome": "Aracaju",
        "uf": "SE",
        "regiao": "nordeste",
        "capital": True,
        "lat": -10.9472,
        "lng": -37.0731,
        "zoom": 12,
        "timezone": "America/Maceio",
        "pc": "PCSE",
        "pm": "PMSE",
        "g1": "https://g1.globo.com/rss/g1/se/sergipe/",
    },
    {
        "slug": "fortaleza-ce",
        "nome": "Fortaleza",
        "uf": "CE",
        "regiao": "nordeste",
        "capital": True,
        "lat": -3.7319,
        "lng": -38.5267,
        "zoom": 12,
        "timezone": "America/Fortaleza",
        "pc": "PCCE",
        "pm": "PMCE",
        "g1": "https://g1.globo.com/rss/g1/ce/ceara/",
    },
    {
        "slug": "joao-pessoa-pb",
        "nome": "João Pessoa",
        "uf": "PB",
        "regiao": "nordeste",
        "capital": True,
        "lat": -7.1195,
        "lng": -34.8450,
        "zoom": 12,
        "timezone": "America/Fortaleza",
        "pc": "PCPB",
        "pm": "PMPB",
        "g1": "https://g1.globo.com/rss/g1/pb/paraiba/",
    },
    {
        "slug": "maceio-al",
        "nome": "Maceió",
        "uf": "AL",
        "regiao": "nordeste",
        "capital": True,
        "lat": -9.6658,
        "lng": -35.7353,
        "zoom": 12,
        "timezone": "America/Maceio",
        "pc": "PCAL",
        "pm": "PMAL",
        "g1": "https://g1.globo.com/rss/g1/al/alagoas/",
    },
    {
        "slug": "natal-rn",
        "nome": "Natal",
        "uf": "RN",
        "regiao": "nordeste",
        "capital": True,
        "lat": -5.7945,
        "lng": -35.2110,
        "zoom": 12,
        "timezone": "America/Fortaleza",
        "pc": "PCRN",
        "pm": "PMRN",
        "g1": "https://g1.globo.com/rss/g1/rn/rio-grande-do-norte/",
    },
    {
        "slug": "recife-pe",
        "nome": "Recife",
        "uf": "PE",
        "regiao": "nordeste",
        "capital": True,
        "lat": -8.0476,
        "lng": -34.8770,
        "zoom": 12,
        "timezone": "America/Recife",
        "pc": "PCPE",
        "pm": "PMPE",
        "g1": "https://g1.globo.com/rss/g1/pe/pernambuco/",
    },
    {
        "slug": "salvador-ba",
        "nome": "Salvador",
        "uf": "BA",
        "regiao": "nordeste",
        "capital": True,
        "lat": -12.9714,
        "lng": -38.5014,
        "zoom": 12,
        "timezone": "America/Bahia",
        "pc": "PCBA",
        "pm": "PMBA",
        "g1": "https://g1.globo.com/rss/g1/ba/bahia/",
    },
    {
        "slug": "sao-luis-ma",
        "nome": "São Luís",
        "uf": "MA",
        "regiao": "nordeste",
        "capital": True,
        "lat": -2.5307,
        "lng": -44.3068,
        "zoom": 12,
        "timezone": "America/Fortaleza",
        "pc": "PCMA",
        "pm": "PMMA",
        "g1": "https://g1.globo.com/rss/g1/ma/maranhao/",
    },
    {
        "slug": "teresina-pi",
        "nome": "Teresina",
        "uf": "PI",
        "regiao": "nordeste",
        "capital": True,
        "lat": -5.0892,
        "lng": -42.8019,
        "zoom": 12,
        "timezone": "America/Fortaleza",
        "pc": "PCPI",
        "pm": "PMPI",
        "g1": "https://g1.globo.com/rss/g1/pi/piaui/",
    },
    # --- CENTRO-OESTE (4) ---
    {
        "slug": "brasilia-df",
        "nome": "Brasília",
        "uf": "DF",
        "regiao": "centro-oeste",
        "capital": True,
        "lat": -15.7939,
        "lng": -47.8828,
        "zoom": 11,
        "timezone": "America/Sao_Paulo",
        "pc": "PCDF",
        "pm": "PMDF",
        "g1": "https://g1.globo.com/rss/g1/df/distrito-federal/",
    },
    {
        "slug": "campo-grande-ms",
        "nome": "Campo Grande",
        "uf": "MS",
        "regiao": "centro-oeste",
        "capital": True,
        "lat": -20.4697,
        "lng": -54.6201,
        "zoom": 12,
        "timezone": "America/Campo_Grande",
        "pc": "PCMS",
        "pm": "PMMS",
        "g1": "https://g1.globo.com/rss/g1/ms/mato-grosso-do-sul/",
    },
    {
        "slug": "cuiaba-mt",
        "nome": "Cuiabá",
        "uf": "MT",
        "regiao": "centro-oeste",
        "capital": True,
        "lat": -15.6014,
        "lng": -56.0979,
        "zoom": 12,
        "timezone": "America/Cuiaba",
        "pc": "PJC-MT",
        "pm": "PMMT",
        "g1": "https://g1.globo.com/rss/g1/mt/mato-grosso/",
    },
    {
        "slug": "goiania-go",
        "nome": "Goiânia",
        "uf": "GO",
        "regiao": "centro-oeste",
        "capital": True,
        "lat": -16.6869,
        "lng": -49.2648,
        "zoom": 12,
        "timezone": "America/Sao_Paulo",
        "pc": "PCGO",
        "pm": "PMGO",
        "g1": "https://g1.globo.com/rss/g1/go/goias/",
    },
    # --- SUDESTE (4) ---
    {
        "slug": "belo-horizonte-mg",
        "nome": "Belo Horizonte",
        "uf": "MG",
        "regiao": "sudeste",
        "capital": True,
        "lat": -19.9167,
        "lng": -43.9345,
        "zoom": 12,
        "timezone": "America/Sao_Paulo",
        "pc": "PCMG",
        "pm": "PMMG",
        "g1": "https://g1.globo.com/rss/g1/mg/minas-gerais/",
    },
    {
        "slug": "rio-de-janeiro-rj",
        "nome": "Rio de Janeiro",
        "uf": "RJ",
        "regiao": "sudeste",
        "capital": True,
        "lat": -22.9068,
        "lng": -43.1729,
        "zoom": 11,
        "timezone": "America/Sao_Paulo",
        "pc": "PCERJ",
        "pm": "PMERJ",
        "g1": "https://g1.globo.com/rss/g1/rj/rio-de-janeiro/",
    },
    {
        "slug": "sao-paulo-sp",
        "nome": "São Paulo",
        "uf": "SP",
        "regiao": "sudeste",
        "capital": True,
        "lat": -23.5505,
        "lng": -46.6333,
        "zoom": 11,
        "timezone": "America/Sao_Paulo",
        "pc": "PCSP",
        "pm": "PMSP",
        "g1": "https://g1.globo.com/rss/g1/sp/sao-paulo/",
    },
    {
        "slug": "vitoria-es",
        "nome": "Vitória",
        "uf": "ES",
        "regiao": "sudeste",
        "capital": True,
        "lat": -20.3155,
        "lng": -40.3128,
        "zoom": 12,
        "timezone": "America/Sao_Paulo",
        "pc": "PCES",
        "pm": "PMES",
        "g1": "https://g1.globo.com/rss/g1/es/espirito-santo/",
    },
    # --- SUL (3 capitais + Maringá) ---
    {
        "slug": "curitiba-pr",
        "nome": "Curitiba",
        "uf": "PR",
        "regiao": "sul",
        "capital": True,
        "lat": -25.4284,
        "lng": -49.2733,
        "zoom": 12,
        "timezone": "America/Sao_Paulo",
        "pc": "PCPR",
        "pm": "PMPR",
        "g1": "https://g1.globo.com/rss/g1/pr/parana/",
    },
    {
        "slug": "florianopolis-sc",
        "nome": "Florianópolis",
        "uf": "SC",
        "regiao": "sul",
        "capital": True,
        "lat": -27.5954,
        "lng": -48.5480,
        "zoom": 12,
        "timezone": "America/Sao_Paulo",
        "pc": "PCSC",
        "pm": "PMSC",
        "g1": "https://g1.globo.com/rss/g1/sc/santa-catarina/",
    },
    {
        "slug": "porto-alegre-rs",
        "nome": "Porto Alegre",
        "uf": "RS",
        "regiao": "sul",
        "capital": True,
        "lat": -30.0346,
        "lng": -51.2177,
        "zoom": 12,
        "timezone": "America/Sao_Paulo",
        "pc": "PCRS",
        "pm": "Brigada Militar",
        "g1": "https://g1.globo.com/rss/g1/rs/rio-grande-do-sul/",
    },
    {
        "slug": "maringa-pr",
        "nome": "Maringá",
        "uf": "PR",
        "regiao": "sul",
        "capital": False,
        "lat": -23.4252,
        "lng": -51.9336,
        "zoom": 13,
        "timezone": "America/Sao_Paulo",
        "pc": "PCPR",
        "pm": "PMPR",
        "g1": "https://g1.globo.com/rss/g1/pr/norte-noroeste/",
    },
]


def gnews_rss_url(query: str) -> str:
    q = urllib.parse.quote(query, safe="")
    return f"https://news.google.com/rss/search?q={q}&hl=pt-BR&gl=BR&ceid=BR:pt-419"


def build_sources_for_city(c: dict[str, Any]) -> list[dict[str, Any]]:
    slug = c["slug"]
    nome = c["nome"]
    uf = c["uf"]
    pc = c["pc"]
    pm = c["pm"]
    place = c.get("query_place") or f'"{nome}"'

    sources = [
        {
            "city_slug": slug,
            "nome": f"Google News Crimes — {nome}/{uf}",
            "escopo": "local",
            "tipo_coleta": "gnews_rss",
            "url": gnews_rss_url(
                f"{place} (homicídio OR assalto OR roubo OR furto OR tráfico OR tiroteio OR prisão OR flagrante) when:1d"
            ),
            "config_json": {"target_escopo": "crime", "esfera": "municipal", "origem": "midia"},
            "ativa": True,
        },
        {
            "city_slug": slug,
            "nome": f"PC/PM Operações — {nome}/{uf}",
            "escopo": "pc",
            "tipo_coleta": "gnews_rss",
            "url": gnews_rss_url(
                f'{place} ("Polícia Civil" OR "Polícia Militar" OR "{pc}" OR "{pm}") (operação OR prisão OR mandado OR apreensão) when:2d'
            ),
            "config_json": {"target_escopo": "crime", "esfera": "estadual", "origem": "nota_policial"},
            "ativa": True,
        },
        {
            "city_slug": slug,
            "nome": f"Google News Trânsito — {nome}/{uf}",
            "escopo": "local",
            "tipo_coleta": "gnews_rss",
            "url": gnews_rss_url(
                f'{place} (acidente OR atropelamento OR colisão OR capotamento OR "acidente de moto") when:2d'
            ),
            "config_json": {"target_escopo": "transito", "esfera": "municipal", "origem": "midia"},
            "ativa": True,
        },
        {
            "city_slug": slug,
            "nome": f"Agenda Cultural & Esportes — {nome}/{uf}",
            "escopo": "cultura",
            "tipo_coleta": "gnews_rss",
            "url": gnews_rss_url(
                f'{place} (show OR "corrida de rua" OR teatro OR "stand-up" OR festival OR exposição OR "programação cultural") when:7d'
            ),
            "config_json": {"target_escopo": "evento", "esfera": "municipal", "origem": "agenda_oficial"},
            "ativa": True,
        },
        # Entrega C — Serviços essenciais (o que as pessoas consultam antes de sair de casa)
        {
            "city_slug": slug,
            "nome": f"Energia & Água — {nome}/{uf}",
            "escopo": "energia",
            "tipo_coleta": "gnews_rss",
            "url": gnews_rss_url(
                f'{place} ("falta de energia" OR "falta de luz" OR "desligamento programado" OR "sem energia" OR "falta de água" OR "abastecimento de água" OR "sem água") when:3d'
            ),
            "config_json": {"target_escopo": "servicos", "esfera": "municipal", "origem": "midia"},
            "ativa": True,
        },
        {
            "city_slug": slug,
            "nome": f"Obras & Interdições — {nome}/{uf}",
            "escopo": "obras",
            "tipo_coleta": "gnews_rss",
            "url": gnews_rss_url(
                f'{place} (interdição OR "rua interditada" OR "desvio de trânsito" OR "mudança de mão" OR recapeamento OR "tapa-buraco" OR "obras da prefeitura") when:3d'
            ),
            "config_json": {"target_escopo": "servicos", "esfera": "municipal", "origem": "midia"},
            "ativa": True,
        },
        # Entrega C — Clima & Defesa Civil
        {
            "city_slug": slug,
            "nome": f"Defesa Civil & Clima — {nome}/{uf}",
            "escopo": "defesa_civil",
            "tipo_coleta": "gnews_rss",
            "url": gnews_rss_url(
                f'{place} ("Defesa Civil" OR temporal OR alagamento OR "alerta de chuva" OR granizo OR vendaval OR deslizamento OR "onda de calor") when:2d'
            ),
            "config_json": {"target_escopo": "clima", "esfera": "municipal", "origem": "midia"},
            "ativa": True,
        },
    ]

    # O g1 (campo "g1" do catálogo) não entra aqui: é uma fonte por editoria, ligada a todas as cidades
    # cobertas da UF (build_g1_sources / --g1)
    return sources


NATIONAL_SOURCES: list[dict[str, Any]] = [
    {
        "city_slug": None,
        "nome": "Polícia Federal — Operações Nacionais (Google News)",
        "escopo": "pf",
        "tipo_coleta": "gnews_rss",
        "url": gnews_rss_url('"Polícia Federal" (operação OR mandado OR prisão OR apreensão) when:1d'),
        "config_json": {"target_escopo": "crime", "esfera": "federal", "origem": "nota_policial"},
        "ativa": True,
    },
    {
        "city_slug": None,
        "nome": "Polícia Rodoviária Federal — Ocorrências (Google News)",
        "escopo": "prf",
        "tipo_coleta": "gnews_rss",
        "url": gnews_rss_url(
            '("Polícia Rodoviária Federal" OR PRF) (apreensão OR drogas OR prisão OR operação) when:1d'
        ),
        "config_json": {"target_escopo": "crime", "esfera": "federal", "origem": "nota_policial"},
        "ativa": True,
    },
    {
        "city_slug": None,
        "nome": "Agência Brasil — Justiça & Polícia",
        "escopo": "pf",
        "tipo_coleta": "rss",
        "url": "https://agenciabrasil.ebc.com.br/rss/justica/feed.xml",
        "config_json": {"target_escopo": "crime", "esfera": "federal", "origem": "nota_policial"},
        "ativa": True,
    },
]

EXTRA_LOCAL_SOURCES: list[dict[str, Any]] = [
    {
        "city_slug": "campo-grande-ms",
        "nome": "Campo Grande News — RSS",
        "escopo": "local",
        "tipo_coleta": "rss",
        "url": "https://www.campograndenews.com.br/rss",
        "config_json": {"target_escopo": "mixed", "esfera": "municipal", "origem": "midia"},
        "ativa": True,
    },
    {
        "city_slug": "maringa-pr",
        "nome": "GMC Online Maringá — RSS",
        "escopo": "local",
        "tipo_coleta": "rss",
        "url": "https://gmconline.com.br/feed/",
        "config_json": {"target_escopo": "mixed", "esfera": "municipal", "origem": "midia"},
        "ativa": True,
    },
]


POPULOUS_ROTATION_HOURS = 3

UF_NAMES = {
    "AC": "Acre",
    "AL": "Alagoas",
    "AM": "Amazonas",
    "AP": "Amapá",
    "BA": "Bahia",
    "CE": "Ceará",
    "DF": "Distrito Federal",
    "ES": "Espírito Santo",
    "GO": "Goiás",
    "MA": "Maranhão",
    "MG": "Minas Gerais",
    "MS": "Mato Grosso do Sul",
    "MT": "Mato Grosso",
    "PA": "Pará",
    "PB": "Paraíba",
    "PE": "Pernambuco",
    "PI": "Piauí",
    "PR": "Paraná",
    "RJ": "Rio de Janeiro",
    "RN": "Rio Grande do Norte",
    "RO": "Rondônia",
    "RR": "Roraima",
    "RS": "Rio Grande do Sul",
    "SC": "Santa Catarina",
    "SE": "Sergipe",
    "SP": "São Paulo",
    "TO": "Tocantins",
}


# Nomes de cidade que também são palavras comuns no noticiário ("serra", "salto alto", "pista formosa")
COMMON_WORD_CITY_NAMES = {"serra", "salto", "formosa", "alvorada", "paulista", "trindade", "barreiras", "passos"}


def ambiguous_city_slugs(all_cities: list[dict[str, Any]], targets: list[dict[str, Any]]) -> set[str]:
    """Cidades em que a busca precisa citar o estado junto:
    - outro município com >= 10% da população tem o mesmo nome ou o contém inteiro
      (Cascavel-PR e Cascavel-CE; São José-SC → São José dos Campos; Serra → Serra Talhada),
      mas não Londrina → Nova Londrina nem Santo André-SP → Santo André-PB;
    - o nome é uma palavra comum (COMMON_WORD_CITY_NAMES)."""
    names = {c["slug"]: (normalize_text(c["nome"]), int(c.get("populacao") or 0)) for c in all_cities}
    out: set[str] = set()
    for t in targets:
        n = normalize_text(t["nome"])
        pop = int(t.get("populacao") or 0)
        pattern = re.compile(rf"\b{re.escape(n)}\b")
        for slug, (other, other_pop) in names.items():
            if slug == t["slug"] or not pattern.search(other):
                continue
            if other_pop >= pop * 0.10:
                out.add(t["slug"])
                break
        if n in COMMON_WORD_CITY_NAMES:
            out.add(t["slug"])
    return out


def qualified_place(nome: str, uf: str) -> str:
    """Nome + estado por extenso, ou "Nome UF" como frase (Google News ignora a pontuação de "Nome/UF")."""
    return f'("{nome}" ("{UF_NAMES.get(uf, uf)}" OR "{nome} {uf}"))'


def build_populous_city_sources(
    sb: SupabaseClient, min_pop: int, utilities: dict[str, Any]
) -> tuple[list[dict[str, Any]], int]:
    """Fontes para os municípios com população >= min_pop fora do catálogo (já cadastrados em public.cities
    por seed_brazil_municipalities.py). Mesmos modelos de busca das capitais, com PC/PM da UF; sem G1
    (o feed é estadual e a URL de fonte é única) e em rodízio de POPULOUS_ROTATION_HOURS horas."""
    by_uf = {c["uf"]: c for c in CITIES_CATALOG if c["capital"]}
    catalog_slugs = {c["slug"] for c in CITIES_CATALOG}
    all_cities = sb.get_all("/rest/v1/cities?select=slug,nome,uf,populacao&ativa=eq.true", order="slug")
    targets = [
        r
        for r in all_cities
        if int(r.get("populacao") or 0) >= min_pop and r["slug"] not in catalog_slugs and r["uf"] in by_uf
    ]
    ambiguous = ambiguous_city_slugs(all_cities, targets)
    print(f"Nomes ambíguos (busca exige o estado): {len(ambiguous)}")
    sources: list[dict[str, Any]] = []
    for r in targets:
        state = by_uf[r["uf"]]
        c = {"slug": r["slug"], "nome": r["nome"], "uf": r["uf"], "pc": state["pc"], "pm": state["pm"]}
        if r["slug"] in ambiguous:
            c["query_place"] = qualified_place(r["nome"], r["uf"])
        city_sources = build_sources_for_city(c)
        utility_src = build_utility_source(c, utilities)
        if utility_src:
            city_sources.append(utility_src)
        for src in city_sources:
            src["config_json"] = {**src["config_json"], "rotacao_horas": POPULOUS_ROTATION_HOURS}
        sources.extend(city_sources)
    return sources, len(targets)


# Editorias regionais do g1 (afiliadas da Globo), além das estaduais do campo "g1" de CITIES_CATALOG.
# Lista tirada do menu de cada estado em g1.globo.com (dez/2026); o RSS fica em /rss/g1/<caminho>/.
G1_REGIONAL_FEEDS: list[tuple[str, str, str]] = [
    ("BA", "ba/feira-de-santana-regiao", "Feira de Santana e região"),
    ("CE", "ce/ceara/cariri", "Cariri (Juazeiro do Norte)"),
    ("ES", "es/espirito-santo/norte-noroeste-es", "Norte e Noroeste do ES (Linhares)"),
    ("ES", "es/espirito-santo/sul-es", "Sul e Serrana do ES (Cachoeiro de Itapemirim)"),
    ("MA", "ma/maranhao/regiao-sul", "Região Sul do Maranhão (Balsas)"),
    ("MA", "ma/maranhao/regiao-tocantina", "Região Tocantina (Imperatriz)"),
    ("MG", "mg/centro-oeste", "Centro-Oeste de Minas (Divinópolis)"),
    ("MG", "mg/grande-minas", "Grande Minas (Montes Claros)"),
    ("MG", "mg/sul-de-minas", "Sul de Minas (Varginha, Pouso Alegre)"),
    ("MG", "mg/triangulo-mineiro", "Triângulo Mineiro (Uberlândia, Uberaba)"),
    ("MG", "mg/vales-mg", "Vales de Minas (Ipatinga, Governador Valadares, Teófilo Otoni)"),
    ("MG", "mg/zona-da-mata", "Zona da Mata (Juiz de Fora)"),
    ("PA", "pa/santarem-regiao", "Santarém e região"),
    ("PE", "pe/caruaru-regiao", "Caruaru e região"),
    ("PE", "pe/petrolina-regiao", "Petrolina e região"),
    ("PR", "pr/campos-gerais-sul", "Campos Gerais e Sul (Ponta Grossa)"),
    ("PR", "pr/oeste-sudoeste", "Oeste e Sudoeste (Cascavel, Foz do Iguaçu)"),
    ("RJ", "rj/norte-fluminense", "Norte Fluminense (Campos dos Goytacazes, Macaé)"),
    ("RJ", "rj/regiao-dos-lagos", "Região dos Lagos (Cabo Frio)"),
    ("RJ", "rj/regiao-serrana", "Região Serrana (Petrópolis, Nova Friburgo)"),
    ("RJ", "rj/sul-do-rio-costa-verde", "Sul do Rio e Costa Verde (Volta Redonda)"),
    ("SP", "sp/bauru-marilia", "Bauru e Marília"),
    ("SP", "sp/campinas-regiao", "Campinas e região"),
    ("SP", "sp/itapetininga-regiao", "Itapetininga e região"),
    ("SP", "sp/mogi-das-cruzes-suzano", "Mogi das Cruzes e Suzano"),
    ("SP", "sp/piracicaba-regiao", "Piracicaba e região"),
    ("SP", "sp/presidente-prudente-e-regiao", "Presidente Prudente e região"),
    ("SP", "sp/ribeirao-preto-franca", "Ribeirão Preto e Franca"),
    ("SP", "sp/santos-regiao", "Santos e região"),
    ("SP", "sp/sao-carlos-regiao", "São Carlos e Araraquara"),
    ("SP", "sp/sao-jose-do-rio-preto-aracatuba", "São José do Rio Preto e Araçatuba"),
    ("SP", "sp/sorocaba-jundiai", "Sorocaba e Jundiaí"),
    ("SP", "sp/vale-do-paraiba-regiao", "Vale do Paraíba (São José dos Campos)"),
]


def g1_feed_list() -> list[tuple[str, str, str, str]]:
    """Todas as editorias do g1 como (UF, caminho, rótulo, cidade da fonte): as estaduais (e a do Norte do PR)
    do catálogo ficam com a cidade do catálogo; nas regionais, a cidade sai do rótulo (build_g1_sources)."""
    feeds: list[tuple[str, str, str, str]] = []
    for c in CITIES_CATALOG:
        if c.get("g1"):
            path = c["g1"].split("/rss/g1/", 1)[1].strip("/")
            rotulo = UF_NAMES[c["uf"]] if c["capital"] else c["nome"]
            feeds.append((c["uf"], path, rotulo, c["slug"]))
    return feeds + [(uf, path, rotulo, "") for uf, path, rotulo in G1_REGIONAL_FEEDS]


def build_g1_sources(
    covered: list[dict[str, Any]], existing_active: dict[str, bool], activate: bool
) -> list[dict[str, Any]]:
    """Uma fonte por editoria do g1, ligada a TODAS as cidades cobertas da UF (config_json.cidades, da mais
    populosa para a menos). Com exige_citacao, a matéria só entra se citar uma delas (nome ou bairro) e vai
    para a cidade citada: o feed estadual deixa de despejar o estado inteiro na capital. A cidade da fonte
    (fatia da coleta) é a que dá nome à editoria, ou a mais populosa da UF."""
    by_uf: dict[str, list[dict[str, Any]]] = {}
    for c in sorted(covered, key=lambda c: -int(c.get("populacao") or 0)):
        by_uf.setdefault(c["uf"], []).append(c)
    rows: list[dict[str, Any]] = []
    for uf, path, rotulo, home_slug in g1_feed_list():
        cities = by_uf.get(uf) or []
        if not cities:
            continue
        # Regional: a primeira cidade coberta citada no rótulo ("Vale do Paraíba (São José dos Campos)")
        label = normalize_text(rotulo)
        primary = next((c for c in cities if c["slug"] == home_slug), None) or next(
            (c for c in cities if re.search(rf"\b{re.escape(normalize_text(c['nome']))}\b", label)), cities[0]
        )
        url = f"https://g1.globo.com/rss/g1/{path}/"
        rows.append(
            {
                "city_slug": primary["slug"],
                "nome": f"G1 {uf} — {rotulo}",
                "escopo": "local",
                "tipo_coleta": "rss",
                "url": url,
                "config_json": {
                    "target_escopo": "mixed",
                    "esfera": "municipal",
                    "origem": "midia",
                    "catalogo": "g1",
                    "cidades": [c["slug"] for c in cities],
                    "exige_citacao": True,
                },
                "ativa": True if activate else existing_active.get(url, False),
            }
        )
    return rows


# Jornais com um feed só para mais de um estado: ligados às cidades cobertas de todas as UFs, com citação
# obrigatória. Ex.: o Primeira Página tem seções de MS e de MT, mas elas não publicam feed (só /feed/ geral);
# como fonte curada de Campo Grande, "MT autoriza contrato... em Várzea Grande" ia para Campo Grande.
MULTI_UF_FEEDS = [
    # (nome, url do feed, UFs, cidade da fonte = fatia da coleta)
    ("Primeira Página (MS e MT) — RSS", "https://primeirapagina.com.br/feed/", ("MS", "MT"), "campo-grande-ms"),
]


def build_multi_uf_sources(covered: list[dict[str, Any]], existing_active: dict[str, bool]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    ranked = sorted(covered, key=lambda c: -int(c.get("populacao") or 0))
    for nome, url, ufs, home_slug in MULTI_UF_FEEDS:
        slugs = [c["slug"] for c in ranked if c["uf"] in ufs]
        if home_slug not in slugs:
            continue
        rows.append(
            {
                "city_slug": home_slug,
                "nome": nome,
                "escopo": "local",
                "tipo_coleta": "rss",
                "url": url,
                "config_json": {
                    "target_escopo": "mixed",
                    "esfera": "municipal",
                    "origem": "midia",
                    "catalogo": "multi_uf",
                    "cidades": slugs,
                    "exige_citacao": True,
                },
                "ativa": existing_active.get(url, True),
            }
        )
    return rows


LOCAL_FEEDS_FILE = ROOT_DIR / "data" / "feeds_locais.json"
HOURLY_EXTRA_SLUGS = {"maringa-pr"}


def build_local_feed_sources(sb: SupabaseClient) -> tuple[list[dict[str, Any]], int]:
    """Fontes RSS diretas a partir de data/feeds_locais.json (scripts/build_local_feeds_catalog.py).
    Um feed listado em várias cidades vira UMA fonte com `config_json.cidades` (a coleta atribui a matéria
    à cidade citada); feeds que já são fontes (ex.: G1 estadual das capitais) ficam como estão."""
    data = json.loads(LOCAL_FEEDS_FILE.read_text(encoding="utf-8"))
    cities = {c["slug"]: c for c in sb.get_all("/rest/v1/cities?select=slug,nome,capital,populacao", order="slug")}
    existing = {r["url"] for r in sb.get_all("/rest/v1/sources?select=id,url", order="id")}

    by_feed: dict[str, dict[str, Any]] = {}
    for slug, entry in (data.get("cidades") or {}).items():
        if slug not in cities:
            continue
        for v in entry.get("veiculos") or []:
            f = by_feed.setdefault(v["feed"], {"nome": v["nome"], "site": v["site"], "cidades": []})
            if slug not in f["cidades"]:
                f["cidades"].append(slug)

    rows: list[dict[str, Any]] = []
    skipped = 0
    for feed, f in by_feed.items():
        if feed in existing:
            skipped += 1
            continue
        # Cidade principal: a mais populosa em que o veículo aparece
        f["cidades"].sort(key=lambda s: -int(cities[s].get("populacao") or 0))
        hourly = any(cities[s].get("capital") or s in HOURLY_EXTRA_SLUGS for s in f["cidades"])
        primary = cities[f["cidades"][0]]
        cfg: dict[str, Any] = {
            "target_escopo": "mixed",
            "esfera": "municipal",
            "origem": "midia",
            "cidades": f["cidades"],
            "catalogo": "guiademidia",
            "site": f["site"],
        }
        if not hourly:
            cfg["rotacao_horas"] = POPULOUS_ROTATION_HOURS
        rows.append(
            {
                "city_slug": primary["slug"],
                "nome": f"{f['nome']} (RSS) — {primary['nome']}"
                + (f" +{len(f['cidades']) - 1}" if len(f["cidades"]) > 1 else ""),
                "escopo": "local",
                "tipo_coleta": "rss",
                "url": feed,
                "config_json": cfg,
                "ativa": True,
            }
        )
    return rows, skipped


def main() -> int:
    parser = argparse.ArgumentParser(description="Seed das 27 capitais + Maringá e fontes de coleta no Supabase.")
    parser.add_argument("--dry-run", action="store_true", help="Apenas valida e exibe resumo sem gravar.")
    parser.add_argument(
        "--only-activate",
        type=str,
        default="",
        help="Lista opcional de slugs separados por vírgula para manter ativa=true (vazio ativa todas as 28).",
    )
    parser.add_argument(
        "--populosas",
        type=int,
        default=0,
        metavar="MIN_POP",
        help="Cadastra só as fontes dos municípios com população >= MIN_POP (ex.: 100000), sem tocar no catálogo.",
    )
    parser.add_argument(
        "--feeds-locais",
        action="store_true",
        help="Cadastra os feeds RSS diretos de data/feeds_locais.json (catálogo de jornais locais).",
    )
    parser.add_argument(
        "--g1",
        action="store_true",
        help="Cadastra/atualiza as editorias do g1 (estaduais + regionais) e os jornais de mais de um estado "
        "(MULTI_UF_FEEDS), ligados às cidades cobertas de cada UF.",
    )
    parser.add_argument(
        "--ativar",
        action="store_true",
        help="Com --g1: deixa todas as editorias ativas (sem ele, cada uma mantém o estado atual; novas entram pausadas).",
    )
    args = parser.parse_args()

    if args.g1:
        dev_vars = load_local_dev_vars()
        sb = SupabaseClient(get_env("SUPABASE_URL", dev_vars), get_env("SUPABASE_SERVICE_ROLE_KEY", dev_vars))
        src_rows = sb.get_all("/rest/v1/sources?select=id,city_slug,url,ativa", order="id")
        covered_slugs = {r["city_slug"] for r in src_rows if r.get("city_slug")}
        cities = sb.get_all("/rest/v1/cities?select=slug,nome,uf,populacao", order="slug")
        covered = [c for c in cities if c["slug"] in covered_slugs]
        existing = {r["url"]: bool(r["ativa"]) for r in src_rows if "g1.globo.com/rss/g1/" in r["url"]}
        rows = build_g1_sources(covered, existing, args.ativar)
        rows += build_multi_uf_sources(covered, {r["url"]: bool(r["ativa"]) for r in src_rows})
        for r in rows:
            n = len(r["config_json"]["cidades"])
            print(f"  {'ativa  ' if r['ativa'] else 'pausada'} | {r['nome']} | {r['city_slug']} | {n} cidade(s)")
        print(f"Editorias do g1: {len(rows)} | cidades cobertas: {len(covered)}")
        if args.dry_run:
            print("Modo --dry-run concluído (nenhum dado enviado).")
            return 0
        print(f"Seed concluído! Upserts: sources={sb.upsert('sources', 'url', rows)}.")
        return 0

    if args.feeds_locais:
        dev_vars = load_local_dev_vars()
        sb = SupabaseClient(get_env("SUPABASE_URL", dev_vars), get_env("SUPABASE_SERVICE_ROLE_KEY", dev_vars))
        rows, skipped = build_local_feed_sources(sb)
        regional = sum(1 for r in rows if len(r["config_json"]["cidades"]) >= 3)
        hourly = sum(1 for r in rows if "rotacao_horas" not in r["config_json"])
        print(
            f"Feeds diretos: {len(rows)} novos ({regional} regionais, {hourly} de hora em hora) | já cadastrados: {skipped}"
        )
        if args.dry_run:
            for r in rows[:10]:
                print(f"  - {r['nome']} | {r['url']}")
            print("Modo --dry-run concluído (nenhum dado enviado).")
            return 0
        print(f"Seed concluído! Upserts: sources={sb.upsert('sources', 'url', rows)}.")
        return 0

    if args.populosas:
        dev_vars = load_local_dev_vars()
        sb = SupabaseClient(get_env("SUPABASE_URL", dev_vars), get_env("SUPABASE_SERVICE_ROLE_KEY", dev_vars))
        rows, n_cities = build_populous_city_sources(sb, args.populosas, load_utilities())
        print(f"Municípios com população >= {args.populosas:,} fora do catálogo: {n_cities} | fontes: {len(rows)}")
        if args.dry_run:
            for r in rows[:9]:
                print(f"  - {r['nome']}  [{r['config_json'].get('target_escopo')}]")
            print("Modo --dry-run concluído (nenhum dado enviado).")
            return 0
        print(f"Seed concluído! Upserts: sources={sb.upsert('sources', 'url', rows)}.")
        return 0

    only_active = {s.strip().lower() for s in args.only_activate.split(",") if s.strip()}
    curated_map = load_curated_sources()
    utilities = load_utilities()

    city_rows: list[dict[str, Any]] = []
    source_rows: list[dict[str, Any]] = []
    seen_urls: set[str] = set()

    for c in CITIES_CATALOG:
        is_active = True if not only_active else (c["slug"] in only_active)
        city_rows.append(
            {
                "slug": c["slug"],
                "nome": c["nome"],
                "uf": c["uf"],
                "regiao": c["regiao"],
                "rotulo": f"{c['nome']} — {c['uf']}",
                "capital": bool(c["capital"]),
                "lat": c["lat"],
                "lng": c["lng"],
                "zoom": c["zoom"],
                "timezone": c["timezone"],
                "bbox_json": _bbox(c["lat"], c["lng"], delta=0.45 if c["zoom"] <= 11 else 0.32),
                "ativa": is_active,
            }
        )
        city_sources = build_sources_for_city(c)
        utility_src = build_utility_source(c, utilities)
        if utility_src:
            city_sources.append(utility_src)
        if c["slug"] in curated_map:
            city_sources.extend(build_curated_sources_for_city(c, curated_map[c["slug"]]))
        for src in city_sources:
            if src["url"] not in seen_urls:
                seen_urls.add(src["url"])
                source_rows.append(src)

    for src in EXTRA_LOCAL_SOURCES + NATIONAL_SOURCES:
        if src["url"] not in seen_urls:
            seen_urls.add(src["url"])
            source_rows.append(src)

    active_count = sum(1 for r in city_rows if r["ativa"])
    print(f"Cidades preparadas: {len(city_rows)} ({active_count} ativas) | Fontes preparadas: {len(source_rows)}")
    if args.dry_run:
        print("Modo --dry-run concluído (nenhum dado enviado).")
        return 0

    dev_vars = load_local_dev_vars()
    sb_url = get_env("SUPABASE_URL", dev_vars)
    sb_key = get_env("SUPABASE_SERVICE_ROLE_KEY", dev_vars)
    if not sb_url or not sb_key:
        print("Erro: defina SUPABASE_URL e SUPABASE_SERVICE_ROLE_KEY.", file=sys.stderr)
        return 1

    sb = SupabaseClient(sb_url, sb_key)
    n_cities = sb.upsert("cities", "slug", city_rows)
    n_sources = sb.upsert("sources", "url", source_rows)
    print(f"Seed concluído no Supabase! Upserts: cities={n_cities}, sources={n_sources}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
