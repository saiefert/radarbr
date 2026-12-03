#!/usr/bin/env python3
"""
RadarBR — Coletor de Empregos (Camada Empregos).

Fonte nacional gratuita, JSON estruturado, sem chave (custo zero de LLM):
  API pública do Radar de Empregos -> https://radardeempregos.com/api/portal/jobs

Regras de qualidade e proteção de custo:
  - Respeita rate limit da API (<= 1.8 req/s) e retry em 429/503.
  - Classifica cada vaga em 8 áreas (`JOB_TYPES`) + perfil de experiência (`aprendiz_estagio`,
    `inicio`, `experiencia`, `lideranca`, `nao_informado`) e modalidade (`presencial`, `hibrido`, `remoto`).
  - NUNCA geocodifica consultorias de RH, recrutadoras, agregadores ou vagas confidenciais:
    se a vaga citar bairro explícito da cidade, plota no bairro; senão fica como abrangência
    municipal (`precisao='cidade'`, `local_a_confirmar=True`) para aparecer no card lateral/flutuante.
  - NUNCA chuta filial de redes multi-loja (farmácias, varejo, bancos) sem unidade/bairro citado.
  - Empresas contratantes reais na cidade passam por:
    Cache Supabase (hit + cache negativo 30d) -> OSM/Nominatim (grátis) -> Google Places Text Search Pro
    com FieldMask mínimo (5.000 grátis/mês), trava mensal (`GOOGLE_GEO_MONTHLY_LIMIT=3500`) e trava
    por execução (`--max-google-calls`, padrão 40).
  - Validade automática de 14 dias (`data_fim_local`): se a vaga sumir da fonte, expira sozinha.

Uso:
  python scripts/ingest_jobs.py --cidade maringa-pr --dry-run
  python scripts/ingest_jobs.py --cidade maringa-pr --max-google-calls 20
  python scripts/ingest_jobs.py --min-pop 100000 --max-google-calls 40
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import re
import ssl
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from typing import Any

from location_engine import extract_address, find_neighborhood
from radarbr_lib import (
    DEFAULT_USER_AGENT,
    JOB_TYPES,
    LayeredGeocoder,
    SupabaseClient,
    build_dedup_fingerprint,
    get_env,
    load_local_dev_vars,
    load_monitored_cities,
    normalize_text,
    tz_from_name,
)

PORTAL_JOBS_URL = "https://radardeempregos.com/api/portal/jobs"
JOB_TTL_DAYS = 14
JOB_MAX_CAPTURE_AGE_DAYS = 45
DEFAULT_MAX_GOOGLE_PER_RUN = 100
DEFAULT_MAX_OSM_PER_RUN = 300
DEFAULT_MAX_GEO_PER_CITY = 10
DEFAULT_MAX_JSON_PAGES_PER_UF = 8
DEFAULT_GOOGLE_MONTHLY_CAP = 3500
API_MIN_INTERVAL_SEC = 0.6  # <= 1.66 req/s (limite recomendado: 2 req/s)

# Mapeamento das 20+ famílias da API para as 8 áreas da camada Empregos
FAMILY_TO_JOB_TIPO: dict[str, str] = {
    "comercial-vendas": "comercio_vendas",
    "varejo-loja": "comercio_vendas",
    "logistica": "operacoes_logistica",
    "industria": "operacoes_logistica",
    "manutencao": "operacoes_logistica",
    "construcao": "operacoes_logistica",
    "agronegocio": "operacoes_logistica",
    "administrativo": "adm_financas",
    "financeiro": "adm_financas",
    "compras-suprimentos": "adm_financas",
    "rh": "adm_financas",
    "juridico": "adm_financas",
    "gestao-projetos": "adm_financas",
    "atendimento": "atendimento_servicos",
    "hotelaria": "atendimento_servicos",
    "limpeza": "atendimento_servicos",
    "seguranca": "atendimento_servicos",
    "tecnologia": "tecnologia_dados",
    "dados-bi": "tecnologia_dados",
    "engenharia": "tecnologia_dados",
    "saude": "saude",
    "educacao": "educacao_midia",
    "marketing": "educacao_midia",
    "design": "educacao_midia",
}

# Regras determinísticas de fallback quando `family` vem vazio ou "outros"
_TITLE_AREA_RULES: list[tuple[str, tuple[str, ...]]] = [
    (
        "saude",
        (
            "enfermeir",
            "tecnico de enfermagem",
            "farmaceut",
            "fisioterap",
            "nutricion",
            "odontolog",
            "dentista",
            "medic",
            "biomedic",
            "psicolog",
            "hospital",
            "clinica",
            "saude",
        ),
    ),
    (
        "tecnologia_dados",
        (
            "desenvolvedor",
            "programador",
            "software",
            "devops",
            "fullstack",
            "full stack",
            "frontend",
            "backend",
            "dados",
            "data ",
            "qa ",
            "suporte ti",
            "sistemas",
            "engenheiro",
            "engenharia",
            "ti ",
            "analista de ti",
            "crm",
        ),
    ),
    (
        "comercio_vendas",
        (
            "vendedor",
            "vendas",
            "comercial",
            "promotor",
            "repositor",
            "operador de caixa",
            "fiscal de caixa",
            "operador de loja",
            "operador(a) de loja",
            "loja",
            "varejo",
            "consultor de vendas",
            "executivo de vendas",
            "representante comercial",
            "gerente de loja",
        ),
    ),
    (
        "operacoes_logistica",
        (
            "motorista",
            "logistica",
            "estoquista",
            "almoxarif",
            "empilhadeira",
            "producao",
            "operador de producao",
            "mecanico",
            "eletricista",
            "manutencao",
            "soldador",
            "pedreiro",
            "obra",
            "frigorifico",
            "transportes",
            "entregador",
            "frentista",
            "agronegocio",
            "agronom",
        ),
    ),
    (
        "adm_financas",
        (
            "administrativ",
            "financeir",
            "contabil",
            "fiscal",
            "folha de pagamento",
            "recursos humanos",
            "recrutamento",
            "comprador",
            "suprimentos",
            "licitac",
            "faturamento",
            "cobranca",
            "auditor",
            "advogad",
            "juridic",
            "secretaria",
        ),
    ),
    (
        "atendimento_servicos",
        (
            "atendente",
            "recepcion",
            "telemarketing",
            "call center",
            "customer success",
            "sac",
            "cozinheir",
            "garcom",
            "barista",
            "arrumadeira",
            "camareira",
            "copeir",
            "auxiliar de limpeza",
            "zelador",
            "porteiro",
            "vigilante",
            "seguranca patrimonial",
            "sushiman",
        ),
    ),
    (
        "educacao_midia",
        (
            "professor",
            "docente",
            "pedagog",
            "instrutor",
            "monitor escolar",
            "marketing",
            "social media",
            "midia",
            "designer",
            "design grafico",
            "redator",
            "jornalista",
            "comunicacao",
        ),
    ),
]

# Consultorias de RH, recrutadoras, agregadores e vagas confidenciais (NUNCA geocodificar a sede delas!)
_RECRUITER_EXACT = {
    "jobbol",
    "infojobs",
    "catho",
    "gupy",
    "indeed",
    "linkedin",
    "vagas",
    "vagas com",
    "grupo",
    "confidencial",
    "empresa confidencial",
    "sigiloso",
    "anonimo",
    "randstad",
    "adecco",
    "gi group",
    "luandre",
    "manpower",
    "manpowergroup",
    "michael page",
    "page personnel",
    "robert half",
    "kelly services",
    "employer",
    "ciee",
    "iel",
    "instituto euvaldo",
    "instituto euvaldo lodi",
    "euvaldo lodi",
    "nube",
    "super estagios",
    "abre",
    "rhf",
    "rhf talentos",
    "rheserva",
    "funcional recursos",
    "w1 consultoria",
}

_RECRUITER_PATTERNS = re.compile(
    r"\b("
    r"recrutamento|selecao|selecao de pessoal|recursos humanos|gestao de pessoas|"
    r"consultoria em rh|consultoria de rh|agencia de emprego|agencia de empregos|"
    r"talentos?|headhunter|staffing|outsourcing de rh|rhf|jobbol|rheserva|nube|ciee|"
    r"confidencial|sigilosa|trabalho temporario|estagiarios\(as\) e aprendizes|"
    r"terceirizacao|terceirizacoes|terceirizados|temporarios|"
    r"vagas de empregos?|portal de vagas|emprega baixada"
    r")\b",
    re.IGNORECASE,
)

# Grandes redes com múltiplas lojas/agências na mesma cidade:
# só ganham pino se o título citar explicitamente loja/unidade/bairro (ex.: "Zona 01", "loja Coronel Antonino")
_MULTI_BRANCH_PATTERNS = re.compile(
    r"\b("
    r"pague menos|clamed|droga raia|drogasil|raia drogasil|rd saude|farmacia sao joao|farmacias sao joao|"
    r"panvel|nissei|drogaria sao paulo|drogarias pacheco|extrabom|"
    r"magalu|magazine luiza|casas bahia|americanas|lojas americanas|lojas renner|renner|"
    r"riachuelo|c&a|marisa|pernambucanas|havan|lojas cem|vivara|centauro|ri happy|"
    r"lojas - gpa|gpa|pao de acucar|extra mercado|carrefour|atacadao|assai|assai atacadista|"
    r"supermercados bh|muffato|condor|angeloni|bistek|komprao|amigao|"
    r"o boticario|grupo boticario|boticario|cacau show|chillibeans|"
    r"mcdonald|burger king|subway|bobs|habibs|madero|"
    r"banco do brasil|itau|bradesco|santander|caixa economica|sicoob|sicredi|pagbank|c6bank|c6 bank|"
    r"localiza|movida|unidas|correios|vivo|claro|tim brasil|"
    r"mrv|smart fit|smartfit|bluefit|sfera multifranquias"
    r")\b",
    re.IGNORECASE,
)

# Extrai unidade explícita citada no título/resumo (ex.: "loja Coronel Antonino", "Hospital Proncor", "Shopping Catuaí")
_UNIT_HINT_RE = re.compile(
    r"\b((?:loja|unidade|filial|shopping|park|plaza|mall|campus|posto|terminal|hospital|clinica|"
    r"supermercado|hipermercado|atacado|fabrica|agencia)\s+[a-z0-9à-ÿ][a-z0-9à-ÿ\s.]{1,38}?)"
    r"(?:\s*[-–/|,(]|$)",
    re.IGNORECASE,
)

# Palavras que NUNCA são nome de bairro/local dentro de parênteses "( ... - Cidade/UF )"
_PAREN_LOC_NOISE = {
    "presencial",
    "hibrido",
    "remoto",
    "pcd",
    "afirmativa",
    "exclusiva",
    "exclusivo",
    "temporario",
    "temporaria",
    "efetivo",
    "efetiva",
    "aprendiz",
    "estagio",
    "estagiario",
    "trainee",
    "comercial",
    "noturno",
    "diurno",
    "integral",
    "meio periodo",
    "12x36",
    "6x1",
    "5x2",
    "clt",
    "pj",
    "vaga",
    "vagas",
    "urgente",
    "imediato",
}


def classify_job_area(family: str | None, title: str = "") -> str:
    """Mapeia `family` da API (ou título como fallback) para uma das 8 áreas oficiais."""
    fam_norm = normalize_text(family or "").replace(" ", "-")
    if fam_norm in FAMILY_TO_JOB_TIPO:
        return FAMILY_TO_JOB_TIPO[fam_norm]
    t_norm = normalize_text(title)
    for area, keywords in _TITLE_AREA_RULES:
        if any(k in t_norm for k in keywords):
            return area
    return "outro_emprego"


def classify_job_level(seniority: str | None, title: str = "", job_type: str | None = None) -> tuple[str, str]:
    """Retorna (nivel_slug, rotulo_exibicao) entre:
    - aprendiz_estagio: Aprendiz / Estágio / Trainee
    - inicio: 1º Emprego / Júnior / Entrada
    - experiencia: Pleno / Sênior / Especialista
    - lideranca: Liderança / Gerência / Diretoria
    - nao_informado: Não informado
    """
    sen = normalize_text(seniority or "")
    jt = normalize_text(job_type or "")
    t = normalize_text(title or "")
    combined = f"{sen} {jt} {t}"

    # 1. Aprendiz / Estágio / Trainee (prioridade máxima — muito buscado por jovens/estudantes)
    if (
        any(k in sen for k in ("aprendiz", "estagio", "estagiario", "trainee"))
        or any(k in jt for k in ("aprendiz", "estagio", "trainee"))
        or re.search(r"\b(jovem aprendiz|menor aprendiz|aprendiz|estagiari[oa]|estagio|trainee)\b", t)
    ):
        if "aprendiz" in combined:
            return "aprendiz_estagio", "Aprendiz"
        if "estag" in combined:
            return "aprendiz_estagio", "Estágio"
        return "aprendiz_estagio", "Trainee"

    # 2. Liderança / Gerência / Diretoria
    if any(
        k in sen for k in ("gerente", "diretor", "director", "lideranca", "executive", "head", "c-level")
    ) or re.search(
        r"\b(gerente|coordenador(?:a)?|supervisor(?:a)?|diretor(?:a)?|encarregad[oa]|lider de|head de)\b", t
    ):
        return "lideranca", "Liderança"

    # 3. Com experiência (Pleno / Sênior / Especialista)
    if any(k in sen for k in ("pleno", "senior", "especialista", "mid-level", "mid-senior")) or re.search(
        r"\b(pleno|pl\.?|senior|sr\.?|especialista|analista\s+(?:ii|iii|pleno|senior)|consultor\s+(?:pleno|senior))\b",
        t,
    ):
        if "senior" in combined or re.search(r"\bsr\.?\b", t):
            return "experiencia", "Sênior"
        if "especialista" in combined:
            return "experiencia", "Especialista"
        return "experiencia", "Pleno"

    # 4. Início / 1º Emprego / Júnior
    if any(k in sen for k in ("junior", "entry level", "entry-level")) or re.search(
        r"\b(primeiro emprego|1o emprego|sem experiencia|junior|jr\.?|auxiliar|ajudante|assistente|atendente|operador(?:a)?|repositor(?:a)?|caixa|frentista|arrumadeira|camareira|copeir[oa]|promotor(?:a)?)\b",
        t,
    ):
        if "primeiro emprego" in t or "sem experiencia" in t:
            return "inicio", "1º Emprego"
        if "junior" in combined or re.search(r"\bjr\.?\b", t):
            return "inicio", "Júnior"
        return "inicio", "Nível inicial"

    return "nao_informado", ""


def normalize_work_model(work_model: str | None, remote: Any = False, title: str = "") -> str:
    wm = normalize_text(work_model or "")
    t = normalize_text(title or "")
    if "hibrid" in wm or "hibrid" in t:
        return "hibrido"
    if remote is True or "remot" in wm or "home office" in t or re.search(r"\bremoto\b", t):
        return "remoto"
    if "presencial" in wm:
        return "presencial"
    return "presencial"


def is_recruiter_or_aggregator(company: str) -> bool:
    norm = re.sub(r"[^a-z0-9\s()]+", " ", normalize_text(company)).strip()
    if not norm or len(norm) <= 2:
        return True
    if norm in _RECRUITER_EXACT:
        return True
    if _RECRUITER_PATTERNS.search(norm):
        return True
    # Consultoria genérica (ex.: "Acerta Consultoria", "Talentos RH")
    if re.search(r"\bconsultoria\b", norm) and not re.search(
        r"\b(engenharia|ti|software|financeir|contabil|juridic)\b", norm
    ):
        return True
    if re.search(r"\brh\b", norm):
        return True
    return False


def is_multi_branch_chain(company: str) -> bool:
    norm = normalize_text(company)
    if not norm:
        return False
    return bool(_MULTI_BRANCH_PATTERNS.search(norm))


def clean_company_display(company: str) -> str:
    """Remove sufixos de cidade/franquia/ruído do nome da empresa para exibir limpo e geocodificar melhor."""
    raw = re.sub(r"\s+", " ", (company or "")).strip(" -–|/")
    raw = re.sub(r"\s*\|\s*vagas.*$", "", raw, flags=re.IGNORECASE).strip()
    raw = re.sub(r"\s*[-–]\s*cia\.?\s+latino\s+americana\s+de\s+medicamentos.*$", "", raw, flags=re.IGNORECASE).strip()
    raw = re.sub(r"\s*restaurante\s*[-–]\s*arcos\s+dorados.*$", "", raw, flags=re.IGNORECASE).strip()
    raw = re.sub(r"\s*[-–]\s*arcos\s+dorados.*$", "", raw, flags=re.IGNORECASE).strip()
    raw = re.sub(r"\s*[-–]\s*apoio\s+administrativo.*$", "", raw, flags=re.IGNORECASE).strip()
    raw = re.sub(r"\blocaliza\s*&\s*co\b", "Localiza", raw, flags=re.IGNORECASE).strip()
    if (
        "," in raw
        and len(raw.split(",")) >= 2
        and normalize_text(raw.split(",")[0]) in normalize_text(raw.split(",")[1])
    ):
        # Ex.: "ibis, ibis Styles, ibis budget" -> "ibis"
        raw = raw.split(",")[0].strip()
    return raw[:140]


# Setores internos de loja que não identificam endereço/unidade física
_NON_LOCATION_UNIT_WORDS = {
    "pereciveis",
    "bebidas",
    "hortifruti",
    "acougue",
    "padaria",
    "frios",
    "eletro",
    "moda",
    "bazar",
    "mercearia",
    "caixa",
    "vendas",
    "estoque",
    "fisica",
    "virtual",
    "online",
    "propria",
}

# Palavras de cargo/vaga que nunca podem ser confundidas com prefixo de subsidiária/fábrica no título
_ROLE_PREFIX_WORDS = {
    "vaga",
    "vagas",
    "oportunidade",
    "oportunidades",
    "banco",
    "cadastro",
    "programa",
    "estagio",
    "estagiario",
    "estagiaria",
    "aprendiz",
    "jovem",
    "menor",
    "trainee",
    "auxiliar",
    "ajudante",
    "assistente",
    "analista",
    "tecnico",
    "tecnica",
    "operador",
    "operadora",
    "vendedor",
    "vendedora",
    "consultor",
    "consultora",
    "promotor",
    "promotora",
    "atendente",
    "recepcionista",
    "motorista",
    "coordenador",
    "coordenadora",
    "supervisor",
    "supervisora",
    "gerente",
    "lider",
    "diretor",
    "diretora",
    "encarregado",
    "encarregada",
    "chefe",
    "engenheiro",
    "engenheira",
    "desenvolvedor",
    "desenvolvedora",
    "programador",
    "programadora",
    "enfermeiro",
    "enfermeira",
    "farmaceutico",
    "farmaceutica",
    "medico",
    "medica",
    "fisioterapeuta",
    "nutricionista",
    "psicologo",
    "psicologa",
    "dentista",
    "biomedico",
    "professor",
    "professora",
    "instrutor",
    "instrutora",
    "pedagogo",
    "pedagoga",
    "mecanico",
    "eletricista",
    "soldador",
    "pedreiro",
    "carpinteiro",
    "pintor",
    "serralheiro",
    "estoquista",
    "almoxarife",
    "repositor",
    "repositora",
    "caixa",
    "frentista",
    "entregador",
    "porteiro",
    "vigilante",
    "zelador",
    "faxineiro",
    "faxineira",
    "limpeza",
    "copeiro",
    "copeira",
    "cozinheiro",
    "cozinheira",
    "garcom",
    "garconete",
    "barista",
    "camareira",
    "arrumadeira",
    "advogado",
    "advogada",
    "contador",
    "contadora",
    "comprador",
    "compradora",
    "auditor",
    "auditora",
    "secretaria",
    "secretario",
    "designer",
    "redator",
    "jornalista",
    "social",
    "marketing",
    "especialista",
    "pleno",
    "senior",
    "junior",
    "jr",
    "pl",
    "sr",
    "pcd",
    "exclusivo",
    "exclusiva",
}


def _extract_paren_location_hint(text: str, city_name: str) -> str:
    """Extrai bairro/região dentro de parênteses antes da cidade: ex. '( Vila Santos Gomes - Campo Grande/ms )'."""
    if not text or not city_name:
        return ""
    city_norm = normalize_text(city_name)
    if not city_norm or len(city_norm) < 3:
        return ""
    for m in re.finditer(r"\(([^()]{3,90})\)", text):
        inner = re.sub(r"\s+", " ", m.group(1)).strip(" -–/|,:.")
        # Caso 1: "( Vila Santos Gomes - Campo Grande/ms )" ou "( Joquei Club / Campo Grande )"
        parts = re.split(r"\s*[-–|,]\s*", inner, maxsplit=1)
        if len(parts) < 2:
            parts = re.split(r"\s*/\s*", inner, maxsplit=1)
        if len(parts) < 2:
            continue
        left_raw, right_raw = parts[0].strip(" -–/|,:."), parts[1].strip(" -–/|,:.")
        right_norm = normalize_text(right_raw)
        if not re.match(rf"^{re.escape(city_norm)}(?:\s+[a-z]{{2}})?$", right_norm):
            continue
        cand_norm = normalize_text(left_raw)
        if len(cand_norm) >= 3 and cand_norm != city_norm and cand_norm not in _PAREN_LOC_NOISE:
            words = cand_norm.split()
            if 1 <= len(words) <= 5 and not any(w in _ROLE_PREFIX_WORDS for w in words):
                return (left_raw or cand_norm.title())[:80]
    return ""


_JOB_STREET_PREFIX_RE = re.compile(
    r"\b(rua|avenida|av\.?|travessa|alameda|estrada|praça|praca|rodovia)\b",
    re.IGNORECASE,
)


def extract_unit_hint(
    title: str,
    city_name: str = "",
    summary: str = "",
    nb_entries: list[tuple[str, str, float, float]] | None = None,
) -> str:
    """Extrai dica de unidade/loja/shopping/rua/bairro citada no título ou resumo.

    Ordem de prioridade:
      1. Unidade explícita ('Loja Acrissul', 'Hospital Proncor', 'Shopping Catuaí', 'Unidade Zona 01')
      2. Logradouro citado ('Rua Rui Barbosa', 'Av. Afonso Pena')
      3. Local entre parênteses antes da cidade ('( Vila Santos Gomes - Campo Grande/ms )')
      4. Bairro oficial da cidade citado no título/resumo (quando `nb_entries` é fornecido)
    """
    city_norm = normalize_text(city_name)
    for text in (title or "", summary or ""):
        if not text:
            continue
        m = _UNIT_HINT_RE.search(text)
        if m:
            hint = re.sub(r"\s+", " ", m.group(1)).strip(" -–/|,:.")
            hint_norm = normalize_text(hint)
            if hint_norm and len(hint_norm) >= 5:
                suffix = re.sub(r"^(loja|unidade|filial)\s+", "", hint_norm).strip()
                if not (city_norm and suffix == city_norm) and not (
                    suffix and suffix.split()[0] in _NON_LOCATION_UNIT_WORDS
                ):
                    return hint[:80]

    norm_title = _JOB_STREET_PREFIX_RE.sub(lambda mm: mm.group(1).capitalize(), title or "")
    norm_summary = _JOB_STREET_PREFIX_RE.sub(lambda mm: mm.group(1).capitalize(), summary or "")
    street = extract_address(norm_title, norm_summary)
    if street:
        return street[:80]

    for text in (title or "", summary or ""):
        paren_hint = _extract_paren_location_hint(text, city_name)
        if paren_hint:
            return paren_hint

    if nb_entries:
        nb_hit = find_neighborhood(nb_entries, title or "", summary or "")
        if nb_hit:
            return str(nb_hit[0])[:80]

    return ""


def is_single_branch_eligible_city(city: dict[str, Any]) -> bool:
    """Cidades menores (< 150 mil hab.) frequentemente têm só 1 unidade de redes (McDonald's, Assaí, Havan).
    Nelas permitimos consulta `require_unique=True`: se houver 1 unidade real, pina; se houver 2+, vai para o card.
    """
    pop = int(city.get("populacao") or 0)
    return 0 < pop < 150_000


def extract_subsidiary_hint(title: str, city_name: str, company_display: str = "") -> str:
    """Extrai nome de subsidiária/fábrica prefixado antes da cidade no título.
    Ex.: 'Tecglass Botucatu - Ajudante de Produção' (company='Grupo Caio') -> 'Tecglass'.
    """
    if not title or not city_name:
        return ""
    city_norm = normalize_text(city_name)
    if not city_norm or len(city_norm) < 3:
        return ""
    head_match = re.match(r"^\s*([^-–|:]{3,70}?)\s*[-–|:]\s+\S", title)
    if not head_match:
        return ""
    head = re.sub(r"\s+", " ", head_match.group(1)).strip()
    head_norm = normalize_text(head)
    m = re.match(rf"^(.+?)\s*(?:\(|/\s*)?{re.escape(city_norm)}\s*\)?$", head_norm)
    if not m:
        return ""
    prefix_norm = m.group(1).strip(" -–/()|")
    if not prefix_norm or len(prefix_norm) < 3:
        return ""
    words = prefix_norm.split()
    if len(words) > 4:
        return ""
    if any(w in _ROLE_PREFIX_WORDS for w in words):
        return ""
    comp_norm = normalize_text(company_display)
    if comp_norm and (prefix_norm == comp_norm or prefix_norm in comp_norm):
        return ""
    orig_words = re.findall(r"[^\s/()]+", head)
    orig_prefix = " ".join(orig_words[: len(words)]).strip(" -–/()|")
    return (orig_prefix or prefix_norm.title())[:80]


def job_matches_city(job: dict[str, Any], city: dict[str, Any]) -> bool:
    """Garante que a vaga retornada pela busca textual pertence realmente à cidade/UF alvo."""
    city_uf = str(city.get("uf") or "").strip().upper()
    job_uf = str(job.get("uf") or "").strip().upper()
    if job_uf and city_uf and job_uf != city_uf:
        return False

    city_norm = normalize_text(city.get("nome") or "")
    if not city_norm:
        return False

    loc_norm = normalize_text(str(job.get("location") or ""))
    title_norm = normalize_text(str(job.get("title") or ""))

    # Match com fronteira de palavra no campo location (principal) ou título
    pattern = rf"(?<![a-z0-9]){re.escape(city_norm)}(?![a-z0-9])"
    if loc_norm and re.search(pattern, loc_norm):
        return True
    if not job_uf and loc_norm in ("brazil", "brasil", ""):
        return False
    if job_uf == city_uf and re.search(pattern, title_norm):
        return True
    return False


def parse_job_timestamp(job: dict[str, Any], tz_name: str) -> tuple[str, str, str]:
    """Retorna (data_hora_utc_iso, data_local_yyyy_mm_dd, hora_local_hh_mm)."""
    tz, _ = tz_from_name(tz_name)
    for key in ("published_at", "captured_at", "date_posted"):
        raw = str(job.get(key) or "").strip()
        if not raw:
            continue
        try:
            if len(raw) == 10 and re.match(r"^\d{4}-\d{2}-\d{2}$", raw):
                dt_local = datetime.fromisoformat(f"{raw}T12:00:00").replace(tzinfo=tz)
                return dt_local.astimezone(timezone.utc).isoformat(), raw, ""
            dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            dt_local = dt.astimezone(tz)
            has_time = str(job.get("published_at_precision") or "") != "day"
            hora = dt_local.strftime("%H:%M") if has_time else ""
            return dt.astimezone(timezone.utc).isoformat(), dt_local.strftime("%Y-%m-%d"), hora
        except Exception:
            continue
    now_utc = datetime.now(timezone.utc)
    now_local = now_utc.astimezone(tz)
    return now_utc.isoformat(), now_local.strftime("%Y-%m-%d"), now_local.strftime("%H:%M")


def _build_ssl_context() -> ssl.SSLContext:
    """Usa o bundle `certifi` se instalado (evita falso erro de raiz expirada do Let's Encrypt no Windows/Py3.10)."""
    try:
        import certifi

        return ssl.create_default_context(cafile=certifi.where())
    except Exception:
        return ssl.create_default_context()


class PortalJobsClient:
    """Cliente HTTP gentil para `radardeempregos.com/api/portal/jobs` (respeita rate limit e retries)."""

    def __init__(self, base_url: str = PORTAL_JOBS_URL, min_interval: float = API_MIN_INTERVAL_SEC) -> None:
        self.base_url = base_url
        self.min_interval = min_interval
        self._last_req = 0.0
        self._ssl_ctx = _build_ssl_context()

    def _throttle(self) -> None:
        elapsed = time.time() - self._last_req
        if elapsed < self.min_interval:
            time.sleep(self.min_interval - elapsed)
        self._last_req = time.time()

    def _get_text(self, params: dict[str, str]) -> str:
        url = f"{self.base_url}?{urllib.parse.urlencode(params)}"
        for attempt in range(3):
            self._throttle()
            req = urllib.request.Request(
                url,
                headers={"User-Agent": DEFAULT_USER_AGENT, "Accept": "application/json, text/csv"},
            )
            try:
                with urllib.request.urlopen(req, timeout=30, context=self._ssl_ctx) as resp:
                    return resp.read().decode("utf-8-sig")
            except urllib.error.HTTPError as exc:
                if exc.code in (429, 502, 503, 504) and attempt < 2:
                    time.sleep(1.5 * (attempt + 1))
                    continue
                raise
            except Exception:
                if attempt < 2:
                    time.sleep(1.0 * (attempt + 1))
                    continue
                raise
        return ""

    def fetch_uf_jobs(
        self,
        uf: str,
        max_json_pages: int = DEFAULT_MAX_JSON_PAGES_PER_UF,
        csv_supplement: bool = True,
    ) -> list[dict[str, Any]]:
        """Busca vagas ativas de uma UF inteira (sem `q=` nem `desde=30d`, que derrubam ~80% das vagas).

        - Pagina JSON (`limit=100`, traz `family`, `work_model`, `skills`, `origin_domain`).
        - Se a UF tiver mais vagas que `max_json_pages * 100` (ex.: SP, RJ, MG, RS, PR),
          complementa com 1 única chamada CSV (`limit=5000`) para cobrir todas as cidades do estado.
        """
        uf_up = uf.upper()
        collected: list[dict[str, Any]] = []
        seen_ids: set[str] = set()
        total_reported = 0

        for page in range(1, max(1, max_json_pages) + 1):
            raw_txt = self._get_text({"uf": uf_up, "sort": "recentes", "limit": "100", "page": str(page)})
            if not raw_txt:
                break
            data = json.loads(raw_txt)
            total_reported = int(data.get("total") or 0)
            items = data.get("items") or data.get("jobs") or []
            if not isinstance(items, list) or not items:
                break
            for item in items:
                jid = str(item.get("id") or "").strip()
                if jid and jid not in seen_ids:
                    seen_ids.add(jid)
                    collected.append(item)
            if len(items) < 100 or len(collected) >= total_reported:
                break

        if csv_supplement and total_reported > len(collected):
            try:
                csv_txt = self._get_text({"uf": uf_up, "sort": "recentes", "limit": "5000", "format": "csv"})
                for row in csv.DictReader(io.StringIO(csv_txt)):
                    jid = str(row.get("id") or "").strip()
                    if not jid or jid in seen_ids:
                        continue
                    seen_ids.add(jid)
                    remote_flag = normalize_text(row.get("remote") or "") in ("true", "1", "sim", "yes")
                    collected.append(
                        {
                            "id": jid,
                            "title": row.get("title") or "",
                            "company": row.get("company") or "",
                            "location": row.get("location") or "",
                            "uf": uf_up,
                            "remote": remote_flag,
                            "work_model": "remoto" if remote_flag else "presencial",
                            "salary": row.get("salary") or None,
                            "salary_label": row.get("salary") or None,
                            "seniority": row.get("seniority") or None,
                            "job_type": row.get("job_type") or None,
                            "family": None,
                            "source": row.get("source") or "",
                            "origin_domain": row.get("source") or "",
                            "url": row.get("url") or "",
                            "captured_at": row.get("captured_at") or "",
                            "date_posted": row.get("date_posted") or "",
                        }
                    )
            except Exception as exc:
                print(f"[aviso] CSV complementar {uf_up} falhou: {exc}", file=sys.stderr)

        return collected


def job_is_fresh(job: dict[str, Any], today_date: date, max_age_days: int = JOB_MAX_CAPTURE_AGE_DAYS) -> bool:
    """Descarta apenas vagas muito antigas que eventualmente sobrem no portal."""
    for key in ("captured_at", "published_at", "date_posted"):
        raw = str(job.get(key) or "").strip()
        if not raw:
            continue
        m = re.match(r"^(\d{4}-\d{2}-\d{2})", raw)
        if m:
            try:
                d = date.fromisoformat(m.group(1))
                return (today_date - d).days <= max_age_days
            except Exception:
                continue
    return True


def build_job_occurrence(
    job: dict[str, Any],
    city: dict[str, Any],
    geocoder: LayeredGeocoder,
    company_geo_memo: dict[tuple[str, str, str], dict[str, Any] | None],
    today_date: date,
    allow_external_geo: bool = True,
) -> dict[str, Any] | None:
    """Converte uma vaga da API em registro compatível com `public.occurrences` (`escopo='emprego'`)."""
    job_id = str(job.get("id") or "").strip()
    title = re.sub(r"\s+", " ", str(job.get("title") or "")).strip()
    link = str(job.get("url") or "").strip()
    if not job_id or not title or not link.startswith(("http://", "https://")):
        return None

    city_slug = str(city["slug"])
    city_nome = str(city["nome"])
    city_uf = str(city["uf"]).upper()
    tz_name = str(city.get("timezone") or "America/Sao_Paulo")

    company_raw = str(job.get("company") or "").strip()
    company_display = clean_company_display(company_raw)
    # `area_tipo` = área já mapeada pela fonte (ex.: empregos.maringa.com); senão família da API ou título
    area = str(job.get("area_tipo") or "") or classify_job_area(job.get("family"), title)
    if area not in JOB_TYPES:
        area = "outro_emprego"
    nivel, nivel_label = classify_job_level(job.get("seniority"), title, job.get("job_type"))
    modalidade = normalize_work_model(job.get("work_model"), job.get("remote"), title)
    salary_label = str(job.get("salary_label") or job.get("salary") or "").strip()[:80]
    origin_domain = str(
        job.get("origin_domain") or job.get("origin") or job.get("source") or "radardeempregos.com"
    ).strip()

    # A fonte pode marcar agências que o nome não denuncia (ex.: agente de estágio local)
    via_consultoria = bool(job.get("via_consultoria")) or is_recruiter_or_aggregator(company_raw)
    multi_unidade = (not via_consultoria) and is_multi_branch_chain(company_raw)

    # 1. Verifica bairro/unidade explícitos citados no título/resumo (custo zero: dicionário IBGE/CNEFE local)
    # Ignora entradas genéricas que repetem o próprio nome da cidade/distrito-sede (ex.: "Maringá" em Maringá/PR)
    geocoder.load_city_context(city_slug)
    city_norm = normalize_text(city_nome)
    ignored_nb = {city_norm, "sede", "distrito sede", "zona urbana", "area urbana", "centro urbano"}
    nb_entries = [e for e in (geocoder._neighborhoods_by_city.get(city_slug) or []) if e[0] not in ignored_nb]

    job_summary = str(job.get("description") or job.get("resumo") or "").strip()
    unit_hint = extract_unit_hint(title, city_nome, job_summary, nb_entries if modalidade != "remoto" else None)
    subsidiary_hint = (
        extract_subsidiary_hint(title, city_nome, company_display)
        if not via_consultoria and not multi_unidade and modalidade != "remoto"
        else ""
    )
    matched_unit = ""

    nb_match = find_neighborhood(nb_entries, title, unit_hint, job_summary) if modalidade != "remoto" else None
    # Bairro informado pela fonte (campo do anúncio). Vem do cadastro do recrutador: vale para a empresa
    # local que contrata, nunca para consultoria/agência (escritório dela) nem rede multi-loja (sede, não a loja)
    bairro_fonte = str(job.get("bairro") or "").strip()
    if not nb_match and bairro_fonte and modalidade != "remoto" and not via_consultoria and not multi_unidade:
        nb_match = find_neighborhood(nb_entries, bairro_fonte)
    bairro_disp = nb_match[0] if nb_match else ""

    # 2. Resolução de coordenadas (honesta: só vira pino se empresa/unidade ou bairro forem reais!)
    lat = float(city["lat"])
    lng = float(city["lng"])
    precisao = "cidade"
    geo_fonte = "manual"
    endereco = ""
    local_a_confirmar = False

    if modalidade == "remoto":
        # Vaga remota nunca vai como pino no centro nem consome geocodificação
        precisao = "cidade"
        geo_fonte = "manual"
        local_a_confirmar = False
    elif via_consultoria:
        # Regra de ouro: NUNCA geocodificar o endereço do escritório da consultoria/agregador
        if nb_match:
            lat, lng = round(float(nb_match[1]), 6), round(float(nb_match[2]), 6)
            precisao = "bairro"
            geo_fonte = "ibge"
        else:
            precisao = "cidade"
            geo_fonte = "manual"
            local_a_confirmar = True
    elif multi_unidade:
        # Rede multi-loja (Opção A): plota se citar unidade/shopping/rua/bairro, ou em cidades menores
        # se Google Places confirmar unidade única (`require_unique=True`). Caso contrário fica no card.
        geo_hit = None
        hint = unit_hint or bairro_disp
        if hint or is_single_branch_eligible_city(city):
            memo_key = (city_slug, normalize_text(company_display), normalize_text(hint))
            if memo_key not in company_geo_memo:
                company_geo_memo[memo_key] = geocoder.geocode_company(
                    city, company_display, hint, allow_external=allow_external_geo
                )
            geo_hit = company_geo_memo[memo_key]
        if geo_hit:
            lat, lng = geo_hit["lat"], geo_hit["lng"]
            precisao = geo_hit["precisao"]
            geo_fonte = geo_hit["geo_fonte"]
            endereco = geo_hit.get("endereco", "")
            if not bairro_disp and endereco:
                addr_nb = find_neighborhood(nb_entries, endereco)
                if addr_nb:
                    bairro_disp = addr_nb[0]
        elif nb_match:
            lat, lng = round(float(nb_match[1]), 6), round(float(nb_match[2]), 6)
            precisao = "bairro"
            geo_fonte = "ibge"
        else:
            precisao = "cidade"
            geo_fonte = "manual"
            local_a_confirmar = True
    else:
        # Empresa contratante local/identificável: tenta subsidiária do título (ex.: "Tecglass Botucatu - ...")
        # antes da holding/grupo; cada etapa passa por cache -> OSM -> Google Places Pro (deduplicado)
        geo_hit = None
        hint_eff = unit_hint or bairro_disp
        if subsidiary_hint:
            sub_key = (city_slug, normalize_text(subsidiary_hint), normalize_text(hint_eff))
            if sub_key not in company_geo_memo:
                company_geo_memo[sub_key] = geocoder.geocode_company(
                    city, subsidiary_hint, hint_eff, allow_external=allow_external_geo
                )
            geo_hit = company_geo_memo[sub_key]
            if geo_hit:
                matched_unit = subsidiary_hint
        if not geo_hit and company_display:
            memo_key = (city_slug, normalize_text(company_display), normalize_text(hint_eff))
            if memo_key not in company_geo_memo:
                company_geo_memo[memo_key] = geocoder.geocode_company(
                    city, company_display, hint_eff, allow_external=allow_external_geo
                )
            geo_hit = company_geo_memo[memo_key]

        if geo_hit:
            lat, lng = geo_hit["lat"], geo_hit["lng"]
            precisao = geo_hit["precisao"]
            geo_fonte = geo_hit["geo_fonte"]
            endereco = geo_hit.get("endereco", "")
            # Se o endereço formatado citar um bairro conhecido da cidade e não tínhamos bairro ainda, aproveita
            if not bairro_disp and endereco:
                addr_nb = find_neighborhood(nb_entries, endereco)
                if addr_nb:
                    bairro_disp = addr_nb[0]
        elif nb_match:
            lat, lng = round(float(nb_match[1]), 6), round(float(nb_match[2]), 6)
            precisao = "bairro"
            geo_fonte = "ibge"
        else:
            precisao = "cidade"
            geo_fonte = "manual"
            local_a_confirmar = True

    data_hora_utc, data_local, hora_local = parse_job_timestamp(job, tz_name)
    # A fonte pode definir validade própria (ex.: renovação diária pela listagem); padrão: 14 dias
    valid_until = str(job.get("valid_until") or "") or (today_date + timedelta(days=JOB_TTL_DAYS)).isoformat()

    # Resumo compacto legível para busca e card
    resumo_parts: list[str] = []
    if company_display:
        resumo_parts.append(f"Via {company_display}" if via_consultoria else company_display)
    mod_label = {"presencial": "Presencial", "hibrido": "Híbrido", "remoto": "Remoto"}.get(modalidade, "Presencial")
    resumo_parts.append(mod_label)
    if nivel_label:
        resumo_parts.append(nivel_label)
    if salary_label:
        resumo_parts.append(salary_label)
    resumo = " · ".join(resumo_parts)

    skills_raw = job.get("skills") if isinstance(job.get("skills"), list) else []
    skills = [str(s).strip()[:40] for s in skills_raw if str(s).strip()][:5]

    extra_json: dict[str, Any] = {
        "empresa": company_display,
        "modalidade": modalidade,
        "nivel": nivel,
        "nivel_label": nivel_label,
        "via_consultoria": via_consultoria,
        "multi_unidade": multi_unidade,
        "local_a_confirmar": local_a_confirmar,
        "origem_dominio": origin_domain[:80],
    }
    if salary_label:
        extra_json["salario"] = salary_label
    if skills:
        extra_json["habilidades"] = skills
    for key, value in (job.get("extra") or {}).items():
        if value and key not in extra_json:
            extra_json[key] = value

    if matched_unit:
        extra_json["unidade"] = matched_unit
    local_nome_disp = (
        f"{matched_unit} ({company_display})" if matched_unit and company_display else (matched_unit or company_display)
    )

    occ_id = f"job-{city_slug}-{job_id}"
    fp = build_dedup_fingerprint(city_slug, "emprego", data_local, area, bairro_disp, f"{company_display} {title}")

    return {
        "id": occ_id,
        "city_slug": city_slug,
        "escopo": "emprego",
        "esfera": "municipal",
        "tipo": area,
        "titulo": title[:280],
        "resumo": resumo[:1000],
        "data_hora_utc": data_hora_utc,
        "data_local": data_local,
        "hora_local": hora_local or None,
        "data_fim_local": valid_until,
        "hora_fim_local": None,
        "cidade_nome": city_nome,
        "uf": city_uf,
        "local_nome": local_nome_disp[:180] if local_nome_disp else None,
        "bairro": bairro_disp[:140],
        "endereco": endereco[:260],
        "lat": round(lat, 6),
        "lng": round(lng, 6),
        "precisao": precisao,
        "geo_fonte": geo_fonte,
        "origem": "portal_empregos",
        "gratuito": None,
        "gravidade": None,
        "fonte_principal": origin_domain[:140] or "Radar de Empregos",
        "link_principal": link[:600],
        "dedup_fingerprint": fp,
        "extra_json": extra_json,
    }


def prioritize_and_geocode_companies(
    city_job_pairs: list[tuple[dict[str, Any], list[dict[str, Any]]]],
    geocoder: LayeredGeocoder,
    company_geo_memo: dict[tuple[str, str, str], dict[str, Any] | None],
    max_geo_per_city: int = 0,
) -> int:
    """Prioriza empresas NÃO cacheadas globalmente por maior número de vagas iluminadas por 1 chamada.

    Evita que as primeiras capitais consumam toda a cota da execução enquanto grandes empregadores
    do interior (ex.: 20-100 vagas abertas) nunca chegam a ser geocodificados.
    Retorna o total de empresas distintas consultadas externamente.
    """
    candidates: dict[tuple[str, str, str], dict[str, Any]] = {}
    for city, matched_jobs in city_job_pairs:
        if not matched_jobs:
            continue
        city_slug = str(city["slug"])
        city_nome = str(city["nome"])
        geocoder.load_city_context(city_slug)
        city_norm = normalize_text(city_nome)
        ignored_nb = {city_norm, "sede", "distrito sede", "zona urbana", "area urbana", "centro urbano"}
        nb_entries = [e for e in (geocoder._neighborhoods_by_city.get(city_slug) or []) if e[0] not in ignored_nb]

        for job in matched_jobs:
            title = re.sub(r"\s+", " ", str(job.get("title") or "")).strip()
            company_raw = str(job.get("company") or "").strip()
            company_display = clean_company_display(company_raw)
            if not company_display:
                continue
            modalidade = normalize_work_model(job.get("work_model"), job.get("remote"), title)
            if modalidade == "remoto":
                continue
            via_consultoria = bool(job.get("via_consultoria")) or is_recruiter_or_aggregator(company_raw)
            if via_consultoria:
                continue
            multi_unidade = is_multi_branch_chain(company_raw)
            job_summary = str(job.get("description") or job.get("resumo") or "").strip()
            unit_hint = extract_unit_hint(title, city_nome, job_summary, nb_entries)
            nb_match = find_neighborhood(nb_entries, title, unit_hint, job_summary)
            bairro_fonte = str(job.get("bairro") or "").strip()
            if not nb_match and bairro_fonte and not multi_unidade:
                nb_match = find_neighborhood(nb_entries, bairro_fonte)
            bairro_disp = nb_match[0] if nb_match else ""
            hint_eff = unit_hint or bairro_disp

            if multi_unidade and not hint_eff and not is_single_branch_eligible_city(city):
                continue

            subsidiary_hint = "" if multi_unidade else extract_subsidiary_hint(title, city_nome, company_display)
            primary_name = subsidiary_hint or company_display
            fallback_name = company_display if subsidiary_hint else ""
            key = (city_slug, normalize_text(primary_name), normalize_text(hint_eff))

            if key in company_geo_memo or geocoder.has_cached_company(city_slug, primary_name, hint_eff):
                continue

            entry = candidates.get(key)
            if entry is None:
                candidates[key] = {
                    "city": city,
                    "query_name": primary_name,
                    "fallback_name": fallback_name,
                    "hint": hint_eff,
                    "count": 1,
                }
            else:
                entry["count"] += 1

    ranked = sorted(
        candidates.items(),
        key=lambda kv: (
            -kv[1]["count"],
            not bool(kv[1]["city"].get("capital")),
            -(int(kv[1]["city"].get("populacao") or 0)),
            kv[0][0],
            kv[0][1],
        ),
    )

    city_attempts: Counter[str] = Counter()
    attempted = 0
    for key, info in ranked:
        if not (geocoder._can_call_osm() or geocoder._can_call_google()):
            break
        city = info["city"]
        city_slug = str(city["slug"])
        if max_geo_per_city > 0 and city_attempts[city_slug] >= max_geo_per_city:
            continue
        hit = geocoder.geocode_company(city, info["query_name"], info["hint"], allow_external=True)
        company_geo_memo[key] = hit
        city_attempts[city_slug] += 1
        attempted += 1

        # Se a subsidiária do título não foi encontrada, tenta a empresa-mãe enquanto houver orçamento
        fallback = info["fallback_name"]
        if not hit and fallback and (geocoder._can_call_osm() or geocoder._can_call_google()):
            fb_key = (city_slug, normalize_text(fallback), normalize_text(info["hint"]))
            if fb_key not in company_geo_memo and not geocoder.has_cached_company(city_slug, fallback, info["hint"]):
                if max_geo_per_city == 0 or city_attempts[city_slug] < max_geo_per_city:
                    company_geo_memo[fb_key] = geocoder.geocode_company(
                        city, fallback, info["hint"], allow_external=True
                    )
                    city_attempts[city_slug] += 1
                    attempted += 1

    return attempted


def main() -> int:
    parser = argparse.ArgumentParser(description="Coleta vagas de emprego (Radar de Empregos) para o RadarBR")
    parser.add_argument("--cidade", default="", help="Slug de uma cidade específica (ex.: maringa-pr)")
    parser.add_argument("--uf", default="", help="Filtrar cidades monitoradas por UF (ex.: PR)")
    parser.add_argument("--min-pop", type=int, default=100000, help="População mínima para cidades monitoradas")
    parser.add_argument("--max-cities", type=int, default=0, help="Limite opcional de cidades por execução (0 = todas)")
    parser.add_argument("--max-per-city", type=int, default=120, help="Máximo de vagas gravadas por cidade")
    parser.add_argument(
        "--max-json-pages-uf",
        type=int,
        default=DEFAULT_MAX_JSON_PAGES_PER_UF,
        help=f"Páginas JSON (100/pág) por UF antes do complemento CSV (padrão: {DEFAULT_MAX_JSON_PAGES_PER_UF})",
    )
    parser.add_argument(
        "--max-google-calls",
        type=int,
        default=DEFAULT_MAX_GOOGLE_PER_RUN,
        help=f"Trava rígida de chamadas Google Places por execução (padrão: {DEFAULT_MAX_GOOGLE_PER_RUN})",
    )
    parser.add_argument(
        "--max-osm-calls",
        type=int,
        default=DEFAULT_MAX_OSM_PER_RUN,
        help=f"Trava rígida de chamadas OSM/Nominatim por execução (padrão: {DEFAULT_MAX_OSM_PER_RUN})",
    )
    parser.add_argument(
        "--max-geo-per-city",
        type=int,
        default=DEFAULT_MAX_GEO_PER_CITY,
        help=f"Máximo de novas empresas geocodificadas externamente por cidade nesta execução (0 = sem limite; padrão: {DEFAULT_MAX_GEO_PER_CITY})",
    )
    parser.add_argument(
        "--no-google", action="store_true", help="Desliga Google Places e usa apenas Cache + OSM + Bairros"
    )
    parser.add_argument("--no-osm", action="store_true", help="Desliga consultas ao OSM/Nominatim")
    parser.add_argument("--dry-run", action="store_true", help="Não grava no Supabase e não gasta cota paga do Google")
    parser.add_argument(
        "--allow-google-dry-run",
        action="store_true",
        help="Permite testar Google Places mesmo em --dry-run (respeitando --max-google-calls)",
    )
    parser.add_argument("--worker-name", default="ingest-jobs", help="Nome do worker para telemetria")
    args = parser.parse_args()

    dev_vars = load_local_dev_vars()
    sb_url = get_env("SUPABASE_URL", dev_vars)
    sb_key = get_env("SUPABASE_SERVICE_ROLE_KEY", dev_vars)
    google_key = "" if args.no_google else get_env("GOOGLE_MAPS_API_KEY", dev_vars)
    google_monthly_cap = int(get_env("GOOGLE_GEO_MONTHLY_LIMIT", dev_vars, str(DEFAULT_GOOGLE_MONTHLY_CAP)))

    sb: SupabaseClient | None = None
    if sb_url and sb_key:
        sb = SupabaseClient(sb_url, sb_key)
    elif not args.dry_run:
        print("ERRO: SUPABASE_URL e SUPABASE_SERVICE_ROLE_KEY são obrigatórios sem --dry-run.", file=sys.stderr)
        return 1

    cities: list[dict[str, Any]] = []
    if sb:
        if args.cidade:
            q = urllib.parse.quote(args.cidade.strip().lower())
            cities = sb.get_all(
                f"/rest/v1/cities?select=slug,nome,uf,regiao,capital,populacao,lat,lng,timezone,bbox_json&slug=eq.{q}",
                order="slug",
            )
        else:
            cities = load_monitored_cities(sb, min_pop=args.min_pop)
            if args.uf:
                uf_up = args.uf.strip().upper()
                cities = [c for c in cities if str(c.get("uf") or "").upper() == uf_up]
            # Prioriza capitais e cidades mais populosas para o orçamento de geocodificação de empresas
            cities.sort(
                key=lambda c: (not bool(c.get("capital")), -(int(c.get("populacao") or 0)), str(c.get("slug") or ""))
            )
    elif args.cidade:
        # Modo dry-run offline mínimo (ex.: teste local sem credenciais Supabase)
        print(
            "ERRO: Informe SUPABASE_URL/SUPABASE_SERVICE_ROLE_KEY em .dev.vars para carregar metadados da cidade.",
            file=sys.stderr,
        )
        return 1

    if args.max_cities > 0:
        cities = cities[: args.max_cities]

    if not cities:
        print("Nenhuma cidade selecionada para coleta de empregos.")
        return 0

    geocoder = LayeredGeocoder(
        sb=sb,
        google_api_key=google_key,
        google_monthly_cap=google_monthly_cap,
        max_google_calls_per_run=max(0, args.max_google_calls),
        max_osm_calls_per_run=max(0, args.max_osm_calls),
        enable_osm=not args.no_osm,
        dry_run=args.dry_run and not args.allow_google_dry_run,
    )

    run_id = None
    if sb and not args.dry_run:
        try:
            inserted = sb.post(
                "/rest/v1/ingestion_runs",
                {
                    "worker_name": args.worker_name,
                    "regiao": args.uf.upper() if args.uf else ("cidade" if args.cidade else "nacional"),
                    "escopo": "emprego",
                    "status": "running",
                },
            )
            if isinstance(inserted, list) and inserted:
                run_id = inserted[0].get("run_id")
            elif isinstance(inserted, dict):
                run_id = inserted.get("run_id")
        except Exception as exc:
            print(f"[aviso] Falha ao registrar início em ingestion_runs: {exc}", file=sys.stderr)

    client = PortalJobsClient()
    today_date = datetime.now(timezone.utc).date()
    company_geo_memo: dict[tuple[str, str, str], dict[str, Any] | None] = {}
    all_rows: list[dict[str, Any]] = []
    pending_upsert: list[dict[str, Any]] = []
    upserted = 0
    errors: list[str] = []
    total_read = 0
    max_geo_per_city = 0 if args.cidade else max(0, args.max_geo_per_city)

    def flush_pending() -> None:
        nonlocal upserted
        if not sb or args.dry_run or not pending_upsert:
            return
        for i in range(0, len(pending_upsert), 100):
            batch = pending_upsert[i : i + 100]
            sb.upsert("occurrences", "id", batch)
            upserted += len(batch)
        pending_upsert.clear()

    # Fase 1: carrega o pool de vagas por UF (27 chamadas) e casa com todas as cidades monitoradas
    uf_jobs_cache: dict[str, list[dict[str, Any]]] = {}
    uf_errors: set[str] = set()
    city_job_pairs: list[tuple[dict[str, Any], list[dict[str, Any]]]] = []

    for city in cities:
        uf_up = str(city["uf"]).upper()
        if uf_up not in uf_jobs_cache and uf_up not in uf_errors:
            try:
                raw_uf = client.fetch_uf_jobs(uf_up, max_json_pages=args.max_json_pages_uf)
                uf_jobs_cache[uf_up] = [j for j in raw_uf if job_is_fresh(j, today_date)]
                total_read += len(raw_uf)
                print(f"[uf] {uf_up}: {len(uf_jobs_cache[uf_up])}/{len(raw_uf)} vagas ativas carregadas", flush=True)
            except Exception as exc:
                msg = f"UF {uf_up}: {exc}"
                errors.append(msg)
                uf_errors.add(uf_up)
                print(f"[erro] {msg}", file=sys.stderr)
                continue

        uf_pool = uf_jobs_cache.get(uf_up) or []
        matched_jobs = [job for job in uf_pool if job_matches_city(job, city)]
        if args.max_per_city > 0 and len(matched_jobs) > args.max_per_city:
            matched_jobs = matched_jobs[: args.max_per_city]
        comp_freq = Counter(normalize_text(clean_company_display(str(j.get("company") or ""))) for j in matched_jobs)
        matched_jobs.sort(key=lambda j: -comp_freq[normalize_text(clean_company_display(str(j.get("company") or "")))])
        city_job_pairs.append((city, matched_jobs))

    # Fase 2: geocodificação global priorizada por impacto (empresas com mais vagas abertas primeiro, em qualquer cidade)
    ext_companies = prioritize_and_geocode_companies(
        city_job_pairs, geocoder, company_geo_memo, max_geo_per_city=max_geo_per_city
    )
    if ext_companies:
        print(
            f"[geo] {ext_companies} empresas novas consultadas "
            f"(osm={geocoder.osm_calls_used} google_places={geocoder.google_places_calls_used})",
            flush=True,
        )

    # Fase 3: monta e grava as ocorrências usando o cache/memo já aquecido (0 chamadas externas extras)
    for idx_city, (city, matched_jobs) in enumerate(city_job_pairs, start=1):
        city_rows: list[dict[str, Any]] = []
        seen_ids: set[str] = set()
        for job in matched_jobs:
            occ = build_job_occurrence(job, city, geocoder, company_geo_memo, today_date, allow_external_geo=False)
            if not occ or occ["id"] in seen_ids:
                continue
            seen_ids.add(occ["id"])
            city_rows.append(occ)

        all_rows.extend(city_rows)
        pending_upsert.extend(city_rows)
        if len(pending_upsert) >= 250 or idx_city % 15 == 0:
            flush_pending()

        pins_rua = sum(1 for r in city_rows if r["precisao"] == "rua")
        pins_bairro = sum(1 for r in city_rows if r["precisao"] == "bairro")
        sem_local = sum(1 for r in city_rows if r["precisao"] == "cidade")
        if city_rows or len(cities) <= 30:
            print(
                f"[{idx_city}/{len(cities)}] {city['nome']}/{city['uf']}: {len(city_rows)} vagas "
                f"(empresa={pins_rua}, bairro={pins_bairro}, card={sem_local}) "
                f"[osm={geocoder.osm_calls_used} g={geocoder.google_places_calls_used}]",
                flush=True,
            )

    flush_pending()

    if args.dry_run:
        print("\n=== Amostra (dry-run) ===")
        for row in all_rows[:15]:
            ex = row.get("extra_json") or {}
            print(
                f"  [{row['precisao']:6s}|{row['geo_fonte']:6s}] {row['tipo']:20s} | "
                f"{ex.get('nivel_label') or '-':13s} | {ex.get('empresa') or '-':26s} | "
                f"{row['titulo'][:52]} | {row['bairro'] or row['endereco'][:35] or 'Card cidade'}"
            )

    print(
        f"\nResumo Empregos: cidades={len(cities)} lidos={total_read} gravados={upserted} "
        f"cache_hits={geocoder.cache_hits} neg_cache_hits={geocoder.negative_cache_hits} "
        f"osm_calls={geocoder.osm_calls_used} google_places_calls={geocoder.google_places_calls_used} "
        f"erros={len(errors)}"
    )

    if sb and run_id and not args.dry_run:
        status = "ok" if not errors else ("partial" if upserted > 0 else "error")
        try:
            sb.patch(
                f"/rest/v1/ingestion_runs?run_id=eq.{urllib.parse.quote(str(run_id))}",
                {
                    "status": status,
                    "finished_at": datetime.now(timezone.utc).isoformat(),
                    "itens_lidos": total_read,
                    "itens_llm": 0,
                    "novos": upserted,
                    "duplicados": max(0, total_read - len(all_rows)),
                    "google_geo_calls": geocoder.google_calls_used,
                    "erros_json": errors[:30],
                },
            )
        except Exception as exc:
            print(f"[aviso] Falha ao fechar ingestion_runs: {exc}", file=sys.stderr)

    return 0 if (not errors or upserted > 0 or args.dry_run) else 1


if __name__ == "__main__":
    raise SystemExit(main())
