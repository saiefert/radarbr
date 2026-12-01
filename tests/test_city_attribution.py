#!/usr/bin/env python3
"""Atribuição de cidade nas buscas abertas do Google News e rodízio das cidades populosas."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent.parent / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from ingest_worker import needs_city_mention, source_in_rotation, text_mentions_city  # noqa: E402

SAO_PAULO = {"slug": "sao-paulo-sp", "nome": "São Paulo"}
CUIABA = {"slug": "cuiaba-mt", "nome": "Cuiabá"}


class TextMentionsCityTests(unittest.TestCase):
    def test_article_about_another_city_is_rejected(self) -> None:
        # Casos reais que a busca de São Paulo gravou em SP
        self.assertFalse(text_mentions_city(
            "Polícia Militar prende em flagrante suspeito de homicídio na zona rural de Cuiabá", SAO_PAULO, []
        ))
        self.assertFalse(text_mentions_city(
            "Polícias Militar e Civil apreendem grande quantidade de drogas em ações no Sul de Minas", SAO_PAULO, []
        ))
        self.assertFalse(text_mentions_city(
            "Feminicídio, homicídio, tráfico e estupro: foragidos da Justiça são presos em MT", SAO_PAULO, []
        ))

    def test_longer_city_name_does_not_count(self) -> None:
        self.assertFalse(text_mentions_city("Homem é preso em São Paulo do Potengi", SAO_PAULO, []))

    def test_city_or_neighbourhood_mention_is_kept(self) -> None:
        self.assertTrue(text_mentions_city("Homem é morto a tiros na zona leste de São Paulo", SAO_PAULO, []))
        self.assertTrue(text_mentions_city("Tiroteio deixa feridos em Pinheiros", SAO_PAULO, ["pinheiros"]))
        self.assertTrue(text_mentions_city(
            "Polícia Militar prende em flagrante suspeito de homicídio na zona rural de Cuiabá", CUIABA, []
        ))

    def test_only_open_google_news_searches_are_checked(self) -> None:
        self.assertTrue(needs_city_mention({"city_slug": "sao-paulo-sp", "tipo_coleta": "gnews_rss", "config_json": {}}))
        # Portais locais curados (site:) e feeds diretos já são da cidade
        self.assertFalse(needs_city_mention(
            {"city_slug": "sao-paulo-sp", "tipo_coleta": "gnews_rss", "config_json": {"domains": ["agora.com.br"]}}
        ))
        self.assertFalse(needs_city_mention({"city_slug": "maringa-pr", "tipo_coleta": "rss", "config_json": {}}))
        self.assertFalse(needs_city_mention({"city_slug": None, "tipo_coleta": "gnews_rss", "config_json": {}}))


class RotationTests(unittest.TestCase):
    def test_hourly_sources_always_run(self) -> None:
        src = {"city_slug": "maringa-pr", "config_json": {}}
        self.assertTrue(all(source_in_rotation(src, h) for h in range(24)))

    def test_rotating_source_runs_once_every_n_hours(self) -> None:
        src = {"city_slug": "londrina-pr", "config_json": {"rotacao_horas": 3}}
        runs = [h for h in range(24) if source_in_rotation(src, h)]
        self.assertEqual(len(runs), 8)
        self.assertTrue(all(b - a == 3 for a, b in zip(runs, runs[1:])))


if __name__ == "__main__":
    unittest.main()
