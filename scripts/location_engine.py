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
from collections.abc import Iterable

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
CORNER_RE = re.compile(
    rf"\besquina\s+(?:com\s+)?(?:a\s+|o\s+)?({_STREET_TYPES}\s+{_NAME_WORD}(?:\s+(?:{_CONNECTOR}\s+)?{_NAME_WORD}){{0,4}})"
)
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
                corner = CORNER_RE.search(text[m.end() : m.end() + 120])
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
                if norm_name in _GENERIC_NAMES and _GENERIC_FOLLOWERS.match(original[end : end + 6]):
                    continue  # "Centro de Detenção", "Industrial de ..."
                if strict:
                    first = original[idx + 1]
                    if not first.isupper() and not first.isdigit():
                        continue
                return disp, lat, lng
    return _fuzzy_neighborhood(entries, f"{title} {summary}")


def _fuzzy_neighborhood(entries: list[tuple[str, str, float, float]], text: str) -> tuple[str, float, float] | None:
    """Último recurso (só título + resumo): 1 letra de diferença em nomes de 8+ letras
    ("Jardim Alvorda" -> "Jardim Alvorada"). Nomes curtos ficam de fora: erro de 1 letra vira outro bairro."""
    tokens = _fold(text).split()
    for norm_name, disp, lat, lng in entries:
        if len(norm_name) < 8:
            continue
        n_words = len(norm_name.split())
        for i in range(len(tokens) - n_words + 1):
            window = " ".join(t.strip(".,;:!?()\"'") for t in tokens[i : i + n_words])
            if window != norm_name and bounded_edit_distance(window, norm_name, 1) <= 1:
                return disp, lat, lng
    return None


# ---------------------------------------------------------------------------
# Dicionário de logradouros do CNEFE 2022 (IBGE): rua -> coordenada, sem OSM/Google
# ---------------------------------------------------------------------------

_STREET_TYPE_WORDS = {
    "rua",
    "avenida",
    "travessa",
    "alameda",
    "estrada",
    "praca",
    "largo",
    "viaduto",
    "ponte",
    "marginal",
    "rodovia",
    "via",
    "vila",
    "beco",
    "viela",
    "passagem",
    "ladeira",
    "acesso",
    "servidao",
    "quadra",
    "anel",
    "contorno",
    "parque",
    "jardim",
}
_TITLE_WORDS = {
    "doutor",
    "doutora",
    "presidente",
    "governador",
    "professor",
    "professora",
    "coronel",
    "general",
    "marechal",
    "senador",
    "deputado",
    "vereador",
    "prefeito",
    "engenheiro",
    "padre",
    "santo",
    "santa",
    "sao",
    "nossa",
    "senhora",
    "capitao",
    "tenente",
    "brigadeiro",
    "desembargador",
    "ministro",
    "dom",
    "frei",
    "irma",
    "monsenhor",
    "major",
    "sargento",
    "cabo",
    "almirante",
    "comendador",
    "pastor",
    "pioneiro",
    "dona",
    "dr",
    "dra",
}
# Abreviações do noticiário -> forma do CNEFE (texto já normalizado: minúsculas, sem acento)
_STREET_ABBREV = [
    (r"\bav\b\.?", "avenida"),
    (r"\br\b\.", "rua"),
    (r"\btv\b\.?", "travessa"),
    (r"\bal\b\.", "alameda"),
    (r"\bpca\b\.?", "praca"),
    (r"\best\b\.", "estrada"),
    (r"\brod\b\.", "rodovia"),
    (r"\bdr\b\.?", "doutor"),
    (r"\bdra\b\.?", "doutora"),
    (r"\bpres\b\.?", "presidente"),
    (r"\bgov\b\.?", "governador"),
    (r"\bprof\b\.?", "professor"),
    (r"\bprofa\b\.?", "professora"),
    (r"\bcel\b\.?", "coronel"),
    (r"\bgal\b\.?", "general"),
    (r"\bgen\b\.?", "general"),
    (r"\bmal\b\.", "marechal"),
    (r"\bsen\b\.", "senador"),
    (r"\bdep\b\.?", "deputado"),
    (r"\bver\b\.", "vereador"),
    (r"\beng\b\.?", "engenheiro"),
    (r"\bpe\b\.", "padre"),
    (r"\bsto\b\.?", "santo"),
    (r"\bsta\b\.?", "santa"),
    (r"\bcap\b\.?", "capitao"),
    (r"\bten\b\.?", "tenente"),
    (r"\bbrig\b\.?", "brigadeiro"),
    (r"\bdes\b\.?", "desembargador"),
    (r"\bmin\b\.?", "ministro"),
    (r"\bn\.?\s*s(?:ra)?\b\.?", "nossa senhora"),
]
_STREET_ABBREV_RE = [(re.compile(p), r) for p, r in _STREET_ABBREV]
# Rua que atravessa vários bairros: o centro dela só vale como "rua" se for curta
LONG_STREET_ADDRESSES = 400


def normalize_street(name: str) -> str:
    """'Av. Dr. Gastão Vidigal, 1200' -> 'avenida doutor gastao vidigal'."""
    s = _fold(name)
    s = re.split(r"\s+com\s+|,|\s+n[º°o]?\s*\d|\s+\d", s, maxsplit=1)[0]
    for pattern, full in _STREET_ABBREV_RE:
        s = pattern.sub(full, s)
    s = re.sub(r"[^a-z0-9 ]+", " ", s)
    return " ".join(s.split())


def street_core(norm: str) -> str:
    """Nome sem tipo e sem títulos: 'avenida doutor gastao vidigal' -> 'gastao vidigal'."""
    words = norm.split()
    while words and words[0] in _STREET_TYPE_WORDS:
        words = words[1:]
    core = [w for w in words if w not in _TITLE_WORDS]
    return " ".join(core or words)


def _loc_key(name: str) -> str:
    """Localidade comparável: sem acento/caixa e sem zero à esquerda ("ZONA 07" == "Zona 7")."""
    s = " ".join(re.sub(r"[^a-z0-9 ]+", " ", _fold(name or "")).split())
    return re.sub(r"\b0+(\d)", r"\1", s)


class StreetIndex:
    """Índice de uma cidade: nome completo, nome-núcleo (sem tipo/título) e busca fuzzy (1 letra)."""

    def __init__(self, data: dict) -> None:
        self.ruas: dict[str, list] = data.get("ruas") or {}
        self.localidades: dict[str, list] = data.get("localidades") or {}
        self.by_core: dict[str, list[str]] = {}
        for key in self.ruas:
            self.by_core.setdefault(street_core(key), []).append(key)

    def _resolve_key(self, norm: str) -> str | None:
        if norm in self.ruas:
            return norm
        core = street_core(norm)
        cands = self.by_core.get(core) or []
        if not cands and len(core) >= 8:
            cands = [
                k
                for c, ks in self.by_core.items()
                if abs(len(c) - len(core)) <= 1 and bounded_edit_distance(c, core, 1) <= 1
                for k in ks
            ]
        if not cands:
            return None
        if len(cands) == 1:
            return cands[0]
        # Mesmo núcleo em tipos diferentes (Rua X e Avenida X): prefere o tipo citado, senão a mais longa
        first = norm.split()[0] if norm else ""
        same_type = [k for k in cands if k.split()[0] == first]
        pool = same_type or cands
        return max(pool, key=lambda k: self.ruas[k][3])

    def lookup(self, endereco: str, bairro: str = "") -> tuple[str, float, float, str, bool] | None:
        """(nome, lat, lng, localidade do trecho, preciso). `preciso` = trecho do bairro ou rua curta."""
        norm = normalize_street(endereco)
        if not norm or re.fullmatch(r"(?:br|[a-z]{2}) \d{2,3}.*", norm):
            return None  # rodovia: fica com OSM/Google
        key = self._resolve_key(norm)
        if not key:
            return None
        entry = self.ruas[key]
        disp, lat, lng, n = entry[0], entry[1], entry[2], entry[3]
        extra = entry[4] if len(entry) > 4 else None
        segments = extra if isinstance(extra, dict) else {}
        b = _loc_key(bairro)
        if b and segments:
            by_loc = {_loc_key(k): k for k in segments}
            seg_key = by_loc.get(b)
            if seg_key is None and len(b) >= 8 and not re.search(r"\d", b):
                # 1 letra de diferença só em nomes longos SEM número ("Zona 7" nunca vira "Zona 3")
                seg_key = next(
                    (
                        orig
                        for lk, orig in by_loc.items()
                        if not re.search(r"\d", lk) and bounded_edit_distance(lk, b, 1) <= 1
                    ),
                    None,
                )
            if seg_key:
                s_lat, s_lng, _ = segments[seg_key]
                loc = (self.localidades.get(seg_key) or [seg_key.title()])[0]
                return disp, s_lat, s_lng, loc, True
        loc = (self.localidades.get(extra) or [extra.title()])[0] if isinstance(extra, str) else ""
        return disp, lat, lng, loc, n <= LONG_STREET_ADDRESSES or not segments
