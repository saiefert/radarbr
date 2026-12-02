#!/usr/bin/env python3
"""
RadarBR — Funil de categorias: classificador por NOTA antes da LLM (cascata com limiar de confiança).

Cada categoria (escopo, tipo) soma pontos pelos sinais encontrados no título + resumo:
  forte 3.0 ("morto a tiros"), médio 1.5 ("baleado"), fraco 0.5 ("polícia").
O casamento é fuzzy: palavras longas aceitam variação de flexão e até 1 erro de digitação
(Damerau-Levenshtein <= 1), frases exigem todas as palavras em sequência.
Sinais de que a matéria não é uma ocorrência nova (julgamento, estatística, campanha...) tiram pontos de todas.

confiança = nota_1 / (nota_1 + nota_2 + 1)  (a 2ª colocada e uma folga puxam para baixo)
  - confiança >= LIMIAR_REGRA e nota_1 >= NOTA_MINIMA -> decide sem a LLM
  - abaixo disso -> LLM (como antes)
Os limiares são calibrados contra a LLM em notícias reais (scripts de avaliação), não chutados.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from location_engine import bounded_edit_distance
from radarbr_lib import heuristic_classify_item, normalize_text

FORTE, MEDIO, FRACO = 3.0, 1.5, 0.5
NOTA_MINIMA = 3.0
LIMIAR_REGRA = 0.62
PENALIDADE_NAO_OCORRENCIA = 4.0

# (escopo, tipo) -> [(frase, peso)]; frases em texto normalizado (minúsculas, sem acento)
SIGNALS: dict[tuple[str, str], list[tuple[str, float]]] = {
    ("crime", "homicidio"): [
        ("morto a tiros", FORTE),
        ("morta a tiros", FORTE),
        ("mortos a tiros", FORTE),
        ("assassinado", FORTE),
        ("assassinada", FORTE),
        ("homicidio", FORTE),
        ("latrocinio", FORTE),
        ("feminicidio", FORTE),
        ("executado", FORTE),
        ("chacina", FORTE),
        ("morto a facadas", FORTE),
        ("morta a facadas", FORTE),
        ("encontrado morto", MEDIO),
        ("corpo encontrado", MEDIO),
        ("baleado", MEDIO),
        ("morto", FRACO),
    ],
    ("crime", "violencia_sexual"): [
        ("estupro", FORTE),
        ("estuprada", FORTE),
        ("estuprou", FORTE),
        ("importunacao sexual", FORTE),
        ("abuso sexual", FORTE),
        ("assedio sexual", MEDIO),
        ("vulneravel", MEDIO),
    ],
    ("crime", "violencia_domestica"): [
        ("maria da penha", FORTE),
        ("violencia domestica", FORTE),
        ("medida protetiva", FORTE),
        ("agride companheira", FORTE),
        ("agride esposa", FORTE),
        ("ex-companheira", MEDIO),
        ("companheira", FRACO),
    ],
    ("crime", "trafico"): [
        ("trafico de drogas", FORTE),
        ("apreensao de drogas", FORTE),
        ("boca de fumo", FORTE),
        ("preso com drogas", FORTE),
        ("presos com drogas", FORTE),
        ("kg de maconha", FORTE),
        ("kg de cocaina", FORTE),
        ("pes de maconha", FORTE),
        ("entorpecentes", MEDIO),
        ("maconha", MEDIO),
        ("cocaina", MEDIO),
        ("crack", MEDIO),
        ("trafico", MEDIO),
    ],
    ("crime", "veiculo"): [
        ("carro roubado", FORTE),
        ("moto roubada", FORTE),
        ("veiculo roubado", FORTE),
        ("carro furtado", FORTE),
        ("moto furtada", FORTE),
        ("roubo de carro", FORTE),
        ("roubo de moto", FORTE),
        ("furto de veiculo", FORTE),
        ("roubo de veiculo", FORTE),
        ("veiculo recuperado", MEDIO),
        ("desmanche", MEDIO),
    ],
    ("crime", "roubo"): [
        ("assalto a", FORTE),
        ("assaltada", FORTE),
        ("assaltado", FORTE),
        ("arrastao", FORTE),
        ("mao armada", FORTE),
        ("assaltantes", FORTE),
        ("assaltante", FORTE),
        ("roubo", MEDIO),
        ("roubada", MEDIO),
    ],
    ("crime", "furto"): [
        ("furto de", MEDIO),
        ("furtou", MEDIO),
        ("furtada", MEDIO),
        ("furtado", MEDIO),
        ("furto", MEDIO),
    ],
    ("crime", "arma"): [
        ("tiroteio", FORTE),
        ("troca de tiros", FORTE),
        ("porte ilegal de arma", FORTE),
        ("disparos", MEDIO),
        ("arma de fogo", MEDIO),
        ("pistola", MEDIO),
        ("revolver", MEDIO),
        ("fuzil", MEDIO),
    ],
    ("crime", "estelionato"): [
        ("estelionato", FORTE),
        ("golpe do", FORTE),
        ("golpistas", FORTE),
        ("fraude", MEDIO),
        ("golpe", MEDIO),
    ],
    ("crime", "agressao"): [
        ("lesao corporal", FORTE),
        ("espancado", FORTE),
        ("espancada", FORTE),
        ("esfaqueado", MEDIO),
        ("esfaqueada", MEDIO),
        ("agressao", MEDIO),
        ("agredido", MEDIO),
        ("agredida", MEDIO),
        ("briga", FRACO),
    ],
    ("crime", "operacao_policial"): [
        ("operacao", MEDIO),
        ("mandados de prisao", MEDIO),
        ("cumpre mandados", MEDIO),
        ("preso em flagrante", MEDIO),
        ("policia civil", FRACO),
        ("policia militar", FRACO),
        ("preso", FRACO),
        ("prisao", FRACO),
    ],
    ("transito", "atropelamento"): [
        ("atropelado", FORTE),
        ("atropelada", FORTE),
        ("atropelamento", FORTE),
        ("atropela", FORTE),
    ],
    ("transito", "capotamento"): [
        ("capotamento", FORTE),
        ("capota", FORTE),
        ("capotou", FORTE),
        ("tombamento", MEDIO),
        ("tomba", MEDIO),
    ],
    ("transito", "colisao"): [
        ("colisao frontal", FORTE),
        ("colisao entre", FORTE),
        ("batida entre", FORTE),
        ("engavetamento", FORTE),
        ("colisao", MEDIO),
        ("batida", MEDIO),
        ("acidente", FRACO),
    ],
    ("transito", "moto"): [
        ("acidente de moto", FORTE),
        ("motociclista", MEDIO),
        ("motocicleta", MEDIO),
        ("motoboy", MEDIO),
    ],
    ("transito", "fatal"): [
        ("morre em acidente", FORTE),
        ("morre apos acidente", FORTE),
        ("acidente fatal", FORTE),
        ("morre em colisao", FORTE),
        ("morte no transito", FORTE),
        ("morre atropelado", FORTE),
    ],
}

# Matéria que fala de crime/acidente mas não é uma ocorrência nova a mapear
NON_INCIDENT = [
    "julgamento",
    "julgado",
    "condenado",
    "condenada",
    "sentenca",
    "juri",
    "audiencia",
    "absolvido",
    "reu",
    "tribunal",
    "estatistica",
    "indice",
    "pesquisa",
    "levantamento",
    "ranking",
    "balanco",
    "projeto de lei",
    "vereador",
    "deputado",
    "campanha",
    "palestra",
    "concurso",
    "edital",
    "nota de pesar",
    "velorio",
    "sepultado",
    "enterrado",
    "missa",
    "homenagem",
    "aniversario",
    "relembra",
    "anos depois",
    "entenda",
    "saiba",
    "dicas",
    "como evitar",
    "opiniao",
    "entrevista",
    "filme",
    "novela",
    "podcast",
    "documentario",
    "simulado",
    "treinamento",
    # Estatística e balanço ("Pernambuco registra 29 homicídios no fim de semana", "43% dos feminicídios...")
    "registra",
    "registram",
    "soma",
    "somam",
    "numero de",
    "casos de",
    "aumento de",
    "queda de",
    "reducao de",
    "mais vitimas",
    "atendem",
    "atendimentos",
    "por cento",
    "anuario",
    "mapa da violencia",
    "acoes de combate",
]

_WORD_RE = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)?")


def _word_matches(token: str, word: str) -> bool:
    """Igual; mesmo radical (flexão: assaltada/assaltados); ou 1 erro de digitação em palavras longas."""
    if token == word:
        return True
    if len(word) >= 6 and len(token) >= 6 and token[:-2] == word[:-2] and abs(len(token) - len(word)) <= 2:
        return True
    return len(word) >= 5 and bounded_edit_distance(token, word, 1) <= 1


def _phrase_at(tokens: list[str], phrase: str) -> range | None:
    """Posições (tokens) onde a frase casa, ou None."""
    words = phrase.split()
    n = len(words)
    for i in range(len(tokens) - n + 1):
        if all(_word_matches(tokens[i + k], words[k]) for k in range(n)):
            return range(i, i + n)
    return None


def _phrase_in(tokens: list[str], phrase: str) -> bool:
    return _phrase_at(tokens, phrase) is not None


@dataclass
class Score:
    escopo: str
    tipo: str
    nota: float
    confianca: float
    sinais: list[str] = field(default_factory=list)


def score_item(item: dict[str, Any]) -> tuple[Score | None, dict[tuple[str, str], float]]:
    """(melhor categoria com confiança, notas de todas). None se nenhuma categoria pontuou."""
    titulo = item.get("titulo", "")
    resumo = item.get("resumo", "")
    tokens = _WORD_RE.findall(normalize_text(f"{titulo} {resumo}"))
    notas: dict[tuple[str, str], float] = {}
    sinais: dict[tuple[str, str], list[str]] = {}
    for key, signals in SIGNALS.items():
        total = 0.0
        used: set[int] = set()  # cada palavra do texto pontua uma vez por categoria
        for phrase, peso in sorted(signals, key=lambda s: -s[1]):
            span = _phrase_at(tokens, phrase)
            if span is None or used.intersection(span):
                continue
            used.update(span)
            total += peso
            sinais.setdefault(key, []).append(phrase)
        if total:
            notas[key] = total
    if not notas:
        return None, notas
    penalty = sum(PENALIDADE_NAO_OCORRENCIA for m in NON_INCIDENT if _phrase_in(tokens, m))
    if "?" in titulo:
        penalty += PENALIDADE_NAO_OCORRENCIA
    if "%" in titulo:  # porcentagem na manchete: estatística, não ocorrência
        penalty += PENALIDADE_NAO_OCORRENCIA
    ranked = sorted(notas.items(), key=lambda kv: kv[1], reverse=True)
    (best_key, best), second = ranked[0], (ranked[1][1] if len(ranked) > 1 else 0.0)
    best_adj = max(best - penalty, 0.0)
    confianca = best_adj / (best_adj + second + 1.0)
    return Score(best_key[0], best_key[1], best_adj, round(confianca, 3), sinais.get(best_key, [])), notas


def decisive_classify_item(
    item: dict[str, Any],
    target_escopo: str,
    default_esfera: str,
    limiar: float = LIMIAR_REGRA,
    nota_minima: float = NOTA_MINIMA,
) -> dict[str, Any] | None:
    """Classificação sem LLM quando a nota e a confiança passam dos limiares; None = mandar para a LLM."""
    best, _ = score_item(item)
    if best is None or best.nota < nota_minima or best.confianca < limiar:
        return None
    if target_escopo not in (best.escopo, "mixed"):
        return None
    cls = heuristic_classify_item(item, best.escopo, default_esfera)  # esfera, gravidade, endereço simples
    cls.update(
        {
            "relevant": True,
            "escopo": best.escopo,
            "tipo": best.tipo,
            "confianca_regra": best.confianca,
            "sinais_regra": best.sinais,
        }
    )
    if best.escopo == "transito" and best.tipo == "fatal":
        cls["gravidade"] = "fatal"
    return cls
