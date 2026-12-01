#!/usr/bin/env python3
"""
RadarBR — Motor local de localização (sem LLM, sem custo de tokens).

Funil UF -> município -> bairro -> rua sobre o texto da matéria. A cidade vem da fonte e das regras de
atribuição (ingest_worker); aqui ficam as duas etapas finas:
  - Rua: logradouros com nome próprio ("Rua Néo Alves Martins, 1500", "Av. Brasil", "esquina com a Rua X")
    e rodovias ("BR-277", "PR-445, km 12"), procurados no título -> resumo -> corpo.
  - Bairro: nomes do dicionário da cidade (IBGE/OSM + aliases) no título -> resumo -> corpo; no corpo só
    vale com inicial maiúscula no texto original ("no Jardim Alvorada", não "o centro de detenção").

O corpo vem de <content:encoded> (feeds WordPress trazem a matéria inteira): a LLM só recebe título e
resumo curtos, então é aqui que o texto completo vira bairro e rua.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Iterable

_UPPER = "A-ZÁÉÍÓÚÂÊÔÃÕÇÀÜ"
_NAME_WORD = rf"(?:[{_UPPER}0-9][\wÀ-ÿ'’.\-]*)"
_CONNECTOR = r"(?:d[aeo]s?|e)"
_STREET_TYPES = (
    r"(?:Rua|R\.|Avenida|Av\.?|Travessa|Tv\.|Alameda|Al\.|Estrada|Praça|Pça\.?|Largo|Viaduto|Ponte|"
    r"Marginal|Rodovia|Anel Viário|Contorno)"
)
# "Rua Néo Alves Martins", "Avenida Duque de Caxias, 1200", "Av. Brasil nº 45"
STREET_RE = re.compile(
    rf"\b{_STREET_TYPES}\s+{_NAME_WORD}(?:\s+(?:{_CONNECTOR}\s+)?{_NAME_WORD}){{0,5}}"
    rf"(?:\s*,?\s*(?:n[º°o.]?\s*)?\d{{1,5}}\b)?"
)
_UFS = "AC|AL|AM|AP|BA|CE|DF|ES|GO|MA|MG|MS|MT|PA|PB|PE|PI|PR|RJ|RN|RO|RR|RS|SC|SE|SP|TO|BR"
HIGHWAY_RE = re.compile(rf"\b(?:{_UFS})[-\s]?\d{{2,3}}\b(?:\s*,?\s*(?:no\s+|na\s+altura\s+do\s+)?km\s*\d{{1,4}})?")
CORNER_RE = re.compile(rf"\besquina\s+(?:com\s+)?(?:a\s+|o\s+)?({_STREET_TYPES}\s+{_NAME_WORD}(?:\s+(?:{_CONNECTOR}\s+)?{_NAME_WORD}){{0,4}})")
# Nomes que parecem logradouro mas não são lugar da ocorrência
_STREET_STOP = re.compile(r"^(?:Rua|Avenida|Av\.?|Estrada|Praça)\s+(?:Sem|Principal|Nova|Velha)$", re.I)

# Bairro que também é palavra do noticiário: "Centro de Detenção", "Centro de Saúde"
_GENERIC_FOLLOWERS = re.compile(r"^\s+(?:de|da|do|das|dos)\s", re.I)
_GENERIC_NAMES = {"centro", "industrial", "aeroporto", "universitario", "rodoviaria", "comercial", "cidade"}


def bounded_edit_distance(a: str, b: str, limit: int = 1) -> int:
    """Damerau-Levenshtein (transposição conta 1), interrompido ao passar de `limit`."""
    if abs(len(a) - len(b)) > limit:
        return limit + 1
    prev2: list[int] = []
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i] + [0] * len(b)
        row_min = cur[0]
        for j, cb in enumerate(b, 1):
            cost = 0 if ca == cb else 1
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + cost)
            if i > 1 and j > 1 and ca == b[j - 2] and a[i - 2] == cb:
                cur[j] = min(cur[j], prev2[j - 2] + 1)
            row_min = min(row_min, cur[j])
        if row_min > limit:
            return limit + 1
        prev2, prev = prev, cur
    return prev[-1]


# Abreviações de tipo de bairro no noticiário -> forma do dicionário ("Jd. Alvorada" -> "Jardim Alvorada")
_NB_ABBREV = [
    (re.compile(r"\bJd\.?(?=\s)", re.I), "Jardim"),
    (re.compile(r"\bVl\.?(?=\s)", re.I), "Vila"),
    (re.compile(r"\bPq\.?(?=\s)", re.I), "Parque"),
    (re.compile(r"\bRes\.(?=\s)", re.I), "Residencial"),
    (re.compile(r"\bConj\.?(?=\s)", re.I), "Conjunto"),
    (re.compile(r"\bCj\.?(?=\s)", re.I), "Conjunto"),
    (re.compile(r"\bSt\.(?=\s)", re.I), "Setor"),
    (re.compile(r"\bN[úu]c\.?(?=\s)", re.I), "Núcleo"),
    (re.compile(r"\bCh\.(?=\s)", re.I), "Chácara"),
]


def expand_abbreviations(text: str) -> str:
    for pattern, full in _NB_ABBREV:
        text = pattern.sub(full, text)
    return text


def _fold(text: str) -> str:
    """Minúsculas sem acento, mantendo o comprimento (os índices batem com o texto original)."""
    out = []
    for ch in text.lower():
        base = unicodedata.normalize("NFD", ch)
        out.append(base[0] if base else ch)
    return "".join(out)


def _clean_street(raw: str) -> str:
    s = re.sub(r"\s+", " ", raw)
    # Não atravessa o fim da frase: "Praça Central de Ibaté. A Prefeitura" -> "Praça Central de Ibaté"
    # (abreviações como "Av." e "Dr." não são fim de frase: o ponto vem colado numa palavra curta)
    s = re.split(r"(?<=[a-zà-ÿ]{3})\.\s+(?=[A-ZÁÉÍÓÚÂÊÔÃÕÇ])", s, maxsplit=1)[0]
    s = s.strip(" ,.;-")
    return "" if _STREET_STOP.match(s) else s


def extract_address(*texts: str) -> str:
    """Primeiro logradouro (com esquina, se houver) ou rodovia citado, na ordem dos textos (título primeiro)."""
    for text in texts:
        if not text:
            continue
        m = STREET_RE.search(text)
        if m:
            street = _clean_street(m.group(0))
            if street:
                corner = CORNER_RE.search(text[m.end(): m.end() + 120])
                if corner:
                    street = f"{street} com {_clean_street(corner.group(1))}"
                return street[:160]
        h = HIGHWAY_RE.search(text)
        if h:
            return re.sub(r"\s+", " ", h.group(0)).strip()[:60]
    return ""


def find_neighborhood(
    entries: Iterable[tuple[str, str, float, float]],
    title: str,
    summary: str = "",
    body: str = "",
) -> tuple[str, float, float] | None:
    """(nome de exibição, lat, lng) do bairro citado. `entries` = (nome_normalizado, exibição, lat, lng),
    do mais longo ao mais curto (o geocodificador já ordena assim). Título e resumo aceitam o nome em
    qualquer caixa; no corpo, só com inicial maiúscula e fora de expressões genéricas."""
    entries = [e for e in entries if len(e[0]) >= 4]
    title, summary, body = expand_abbreviations(title), expand_abbreviations(summary), expand_abbreviations(body)
    for text, strict in ((title, False), (summary, False), (body, True)):
        if not text:
            continue
        folded = f" {_fold(text)} "
        original = f" {text} "
        if len(folded) != len(original):  # caractere que muda de tamanho ao dobrar: compara sem checar caixa
            strict = False
        for norm_name, disp, lat, lng in entries:
            start = 0
            needle = f" {norm_name}"
            while True:
                idx = folded.find(needle, start)
                if idx < 0:
                    break
                start = idx + 1
                end = idx + len(needle)
                if end < len(folded) and folded[end].isalnum():
                    continue  # "zona 1" dentro de "zona 10"
                if norm_name in _GENERIC_NAMES and _GENERIC_FOLLOWERS.match(original[end:end + 6]):
                    continue  # "Centro de Detenção", "Industrial de ..."
                if strict:
                    first = original[idx + 1]
                    if not first.isupper() and not first.isdigit():
                        continue
                return disp, lat, lng
    return _fuzzy_neighborhood(entries, f"{title} {summary}")


def _fuzzy_neighborhood(
    entries: list[tuple[str, str, float, float]], text: str
) -> tuple[str, float, float] | None:
    """Último recurso (só título + resumo): 1 letra de diferença em nomes de 8+ letras
    ("Jardim Alvorda" -> "Jardim Alvorada"). Nomes curtos ficam de fora: erro de 1 letra vira outro bairro."""
    tokens = _fold(text).split()
    for norm_name, disp, lat, lng in entries:
        if len(norm_name) < 8:
            continue
        n_words = len(norm_name.split())
        for i in range(len(tokens) - n_words + 1):
            window = " ".join(t.strip(".,;:!?()\"'") for t in tokens[i:i + n_words])
            if window != norm_name and bounded_edit_distance(window, norm_name, 1) <= 1:
                return disp, lat, lng
    return None
