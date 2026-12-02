#!/usr/bin/env python3
"""Funil de categorias: só decide sem LLM quando o texto é inequívoco."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent.parent / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from category_rules import decisive_classify_item  # noqa: E402


def item(titulo: str, resumo: str = "") -> dict:
    return {"titulo": titulo, "resumo": resumo, "data_local": "2026-12-01", "hora_local": "10:00"}


class DecisiveRulesTests(unittest.TestCase):
    def test_clear_homicide(self) -> None:
        cls = decisive_classify_item(item("Homem é morto a tiros em bar no Jardim Alvorada"), "crime", "municipal")
        self.assertEqual((cls["escopo"], cls["tipo"], cls["relevant"]), ("crime", "homicidio", True))

    def test_clear_pedestrian_hit(self) -> None:
        cls = decisive_classify_item(item("Idosa é atropelada na Avenida Brasil"), "transito", "municipal")
        self.assertEqual((cls["escopo"], cls["tipo"]), ("transito", "atropelamento"))

    def test_trial_goes_to_llm(self) -> None:
        self.assertIsNone(
            decisive_classify_item(item("Acusado de homicídio é condenado a 20 anos pelo júri"), "crime", "municipal")
        )

    def test_statistics_go_to_llm(self) -> None:
        for t in (
            "Pernambuco registra 29 homicídios no final de semana e soma 241 assassinatos",
            "43% dos feminicídios registrados no Paraná aparecem como passionais",
            "Ações de combate à violência doméstica atendem 10.295 mulheres no Amazonas",
        ):
            self.assertIsNone(decisive_classify_item(item(t), "crime", "municipal"), t)

    def test_question_headline_goes_to_llm(self) -> None:
        self.assertIsNone(
            decisive_classify_item(item("Quem matou o empresário morto a tiros em 2019?"), "crime", "municipal")
        )

    def test_two_categories_go_to_llm(self) -> None:
        # Assalto seguido de atropelamento: crime e trânsito ao mesmo tempo
        self.assertIsNone(
            decisive_classify_item(item("Assaltante foge e é atropelado após roubo"), "crime", "municipal")
        )

    def test_weak_signal_goes_to_llm(self) -> None:
        self.assertIsNone(
            decisive_classify_item(item("Polícia Civil realiza operação no centro"), "crime", "municipal")
        )

    def test_scope_mismatch_goes_to_llm(self) -> None:
        self.assertIsNone(decisive_classify_item(item("Motociclista é atropelado na BR-376"), "crime", "municipal"))


if __name__ == "__main__":
    unittest.main()
