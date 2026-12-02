#!/usr/bin/env python3
"""Atribuição de cidade nas buscas abertas do Google News e rodízio das cidades populosas."""

from __future__ import annotations

import itertools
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
        self.assertFalse(
            text_mentions_city(
                "Polícia Militar prende em flagrante suspeito de homicídio na zona rural de Cuiabá", SAO_PAULO, []
            )
        )
        self.assertFalse(
            text_mentions_city(
                "Polícias Militar e Civil apreendem grande quantidade de drogas em ações no Sul de Minas", SAO_PAULO, []
            )
        )
        self.assertFalse(
            text_mentions_city(
                "Feminicídio, homicídio, tráfico e estupro: foragidos da Justiça são presos em MT", SAO_PAULO, []
            )
        )

    def test_longer_city_name_does_not_count(self) -> None:
        self.assertFalse(text_mentions_city("Homem é preso em São Paulo do Potengi", SAO_PAULO, []))

    def test_city_or_neighbourhood_mention_is_kept(self) -> None:
        self.assertTrue(text_mentions_city("Homem é morto a tiros na zona leste de São Paulo", SAO_PAULO, []))
        self.assertTrue(text_mentions_city("Tiroteio deixa feridos em Pinheiros", SAO_PAULO, ["pinheiros"]))
        self.assertTrue(
            text_mentions_city(
                "Polícia Militar prende em flagrante suspeito de homicídio na zona rural de Cuiabá", CUIABA, []
            )
        )

    def test_only_open_google_news_searches_are_checked(self) -> None:
        self.assertTrue(
            needs_city_mention({"city_slug": "sao-paulo-sp", "tipo_coleta": "gnews_rss", "config_json": {}})
        )
        # Portais locais curados (site:) e feeds diretos já são da cidade
        self.assertFalse(
            needs_city_mention(
                {"city_slug": "sao-paulo-sp", "tipo_coleta": "gnews_rss", "config_json": {"domains": ["agora.com.br"]}}
            )
        )
        self.assertFalse(needs_city_mention({"city_slug": "maringa-pr", "tipo_coleta": "rss", "config_json": {}}))
        self.assertFalse(needs_city_mention({"city_slug": None, "tipo_coleta": "gnews_rss", "config_json": {}}))


CITIES = {
    "londrina-pr": {"slug": "londrina-pr", "nome": "Londrina", "uf": "PR", "capital": False, "populacao": 555937},
    "cambe-pr": {"slug": "cambe-pr", "nome": "Cambé", "uf": "PR", "capital": False, "populacao": 107208},
    "apucarana-pr": {"slug": "apucarana-pr", "nome": "Apucarana", "uf": "PR", "capital": False, "populacao": 130134},
    "curitiba-pr": {"slug": "curitiba-pr", "nome": "Curitiba", "uf": "PR", "capital": True, "populacao": 1773718},
}


def _no_neighbourhoods(_slug: str) -> list[str]:
    return []


class DirectFeedCityTests(unittest.TestCase):
    def setUp(self) -> None:
        from ingest_worker import resolve_direct_feed_city

        self.resolve = resolve_direct_feed_city

    def _src(self, cidades: list[str]) -> dict:
        return {"city_slug": cidades[0], "tipo_coleta": "rss", "config_json": {"cidades": cidades}}

    def test_regional_feed_goes_to_the_city_cited(self) -> None:
        src = self._src(["londrina-pr", "cambe-pr", "apucarana-pr"])
        city = self.resolve(
            src, CITIES["londrina-pr"], "Acidente deixa dois feridos em Cambé", CITIES, _no_neighbourhoods
        )
        self.assertEqual(city["slug"], "cambe-pr")

    def test_regional_feed_without_citation_is_dropped(self) -> None:
        src = self._src(["londrina-pr", "cambe-pr", "apucarana-pr"])
        self.assertIsNone(
            self.resolve(src, CITIES["londrina-pr"], "Homem é preso com drogas", CITIES, _no_neighbourhoods)
        )

    def test_local_paper_keeps_uncited_news(self) -> None:
        src = self._src(["londrina-pr"])
        city = self.resolve(
            src, CITIES["londrina-pr"], "Homem é preso no Jardim Bandeirantes", CITIES, _no_neighbourhoods
        )
        self.assertEqual(city["slug"], "londrina-pr")

    def test_state_feed_that_requires_citation_drops_uncited_news(self) -> None:
        # Editoria estadual do g1 com uma só cidade coberta na UF: sem citar a cidade, não é dela
        src = {
            "city_slug": "curitiba-pr",
            "tipo_coleta": "rss",
            "config_json": {"cidades": ["curitiba-pr"], "exige_citacao": True},
        }
        self.assertIsNone(
            self.resolve(src, CITIES["curitiba-pr"], "Homem é preso com drogas", CITIES, _no_neighbourhoods)
        )
        city = self.resolve(
            src, CITIES["curitiba-pr"], "Homem é preso com drogas em Curitiba", CITIES, _no_neighbourhoods
        )
        self.assertEqual(city["slug"], "curitiba-pr")

    def test_local_paper_drops_news_about_another_city(self) -> None:
        src = self._src(["londrina-pr"])
        self.assertIsNone(
            self.resolve(src, CITIES["londrina-pr"], "Operação prende 5 em Curitiba", CITIES, _no_neighbourhoods)
        )

    def test_common_words_and_state_names_are_not_another_city(self) -> None:
        # Casos reais dos feeds diretos de SP e Campo Grande: Natal-RN, Capitão-RS, Paulistas-MG e Mato Grosso-PB
        # são municípios, mas aqui não são o lugar da notícia
        cities = {
            "sao-paulo-sp": {
                "slug": "sao-paulo-sp",
                "nome": "São Paulo",
                "uf": "SP",
                "capital": True,
                "populacao": 11_000_000,
            },
            "campo-grande-ms": {
                "slug": "campo-grande-ms",
                "nome": "Campo Grande",
                "uf": "MS",
                "capital": True,
                "populacao": 900_000,
            },
            "natal-rn": {"slug": "natal-rn", "nome": "Natal", "uf": "RN", "capital": True, "populacao": 750_000},
            "capitao-rs": {"slug": "capitao-rs", "nome": "Capitão", "uf": "RS", "capital": False, "populacao": 2_600},
            "mato-grosso-pb": {
                "slug": "mato-grosso-pb",
                "nome": "Mato Grosso",
                "uf": "PB",
                "capital": False,
                "populacao": 2_700,
            },
            "fatima-do-sul-ms": {
                "slug": "fatima-do-sul-ms",
                "nome": "Fátima do Sul",
                "uf": "MS",
                "capital": False,
                "populacao": 19_000,
            },
        }
        sp = {"city_slug": "sao-paulo-sp", "tipo_coleta": "rss", "config_json": {"cidades": ["sao-paulo-sp"]}}
        cg = {"city_slug": "campo-grande-ms", "tipo_coleta": "rss", "config_json": {"cidades": ["campo-grande-ms"]}}
        for src, text in [
            (sp, "Natal Iluminado 2026: ônibus natalinos terão passeios gratuitos com saída do Metrô Parada Inglesa"),
            (sp, "PM aloca capitão alvo de medida protetiva para batalhão próximo de vítima"),
            (cg, "Empresas em Mato Grosso do Sul entram na mira de operação contra lavagem de dinheiro"),
        ]:
            city = self.resolve(src, cities[src["city_slug"]], text, cities, _no_neighbourhoods)
            self.assertEqual(city["slug"], src["city_slug"], text)
        self.assertIsNone(
            self.resolve(
                cg,
                cities["campo-grande-ms"],
                "'Seriguela', chefe do CV em Fátima do Sul, morre em confronto com a PM",
                cities,
                _no_neighbourhoods,
            )
        )

    def test_campo_grande_streets_and_neighbourhoods_named_after_places(self) -> None:
        # Jardim dos Estados: ruas com nome de estado; no Centro, ruas com nome de cidade do MS
        cities = {
            slug: {"slug": slug, "nome": nome, "uf": uf, "capital": slug == "campo-grande-ms", "populacao": 1}
            for slug, nome, uf in [
                ("campo-grande-ms", "Campo Grande", "MS"),
                ("campo-grande-al", "Campo Grande", "AL"),
                ("jardim-ms", "Jardim", "MS"),
                ("maracaju-ms", "Maracaju", "MS"),
                ("corumba-ms", "Corumbá", "MS"),
                ("mato-grosso-pb", "Mato Grosso", "PB"),
                ("barra-ba", "Barra", "BA"),
            ]
        }
        cg = {"city_slug": "campo-grande-ms", "tipo_coleta": "rss", "config_json": {"cidades": ["campo-grande-ms"]}}
        for text in [
            "Acidente na Avenida Mato Grosso, no Jardim dos Estados",
            "Batida no cruzamento da Ceará com a Mato Grosso deixa feridos",
            "Acidente no cruzamento da Maracaju com a 14 de Julho",
            "Acidente na Corumbá com a Ceará",
            "Motociclista cai na Rua Maracaju, no Centro",
            "Justiça Itinerante leva atendimento a seis bairros de Campo Grande",
            "Morador de Campo Grande é preso na Barra da Tijuca",
        ]:
            city = self.resolve(cg, cities["campo-grande-ms"], text, cities, _no_neighbourhoods)
            self.assertIsNotNone(city, text)
        for text in ["Homem é preso em Maracaju", "Acidente mata dois em Corumbá", "Assalto a banco em Jardim"]:
            expected = None if "Jardim" not in text else "campo-grande-ms"  # "Jardim" sozinho é fraco: fica
            city = self.resolve(cg, cities["campo-grande-ms"], text, cities, _no_neighbourhoods)
            self.assertEqual(city and city["slug"], expected, text)

    def test_midiamax_boilerplate_footer_and_weak_locative_cities_are_caught(self) -> None:
        # Casos reais que vazaram para Campo Grande-MS em 01/12:
        # 1) rodapé do Midiamax ("Jornal de Campo Grande") sobrepujando "em Aquidauana" e "em Ponta Porã";
        # 2) "Chacina em Natal" ignorada porque "natal" estava bloqueada como palavra fraca;
        # 3) "Centro de Três Lagoas" casando com o bairro "Centro" de Campo Grande;
        # 4) fonte gnews_rss curada (domains) sem config_json.cidades;
        # 5) alerta da "Região Sul" entrando em cidade do Centro-Oeste.
        cities = {
            "campo-grande-ms": {
                "slug": "campo-grande-ms",
                "nome": "Campo Grande",
                "uf": "MS",
                "regiao": "centro-oeste",
                "capital": True,
                "populacao": 900_000,
            },
            "aquidauana-ms": {
                "slug": "aquidauana-ms",
                "nome": "Aquidauana",
                "uf": "MS",
                "regiao": "centro-oeste",
                "capital": False,
                "populacao": 47_000,
            },
            "ponta-pora-ms": {
                "slug": "ponta-pora-ms",
                "nome": "Ponta Porã",
                "uf": "MS",
                "regiao": "centro-oeste",
                "capital": False,
                "populacao": 92_000,
            },
            "tres-lagoas-ms": {
                "slug": "tres-lagoas-ms",
                "nome": "Três Lagoas",
                "uf": "MS",
                "regiao": "centro-oeste",
                "capital": False,
                "populacao": 132_000,
            },
            "navirai-ms": {
                "slug": "navirai-ms",
                "nome": "Naviraí",
                "uf": "MS",
                "regiao": "centro-oeste",
                "capital": False,
                "populacao": 50_000,
            },
            "bonito-ba": {
                "slug": "bonito-ba",
                "nome": "Bonito",
                "uf": "BA",
                "regiao": "nordeste",
                "capital": False,
                "populacao": 15_000,
            },
            "bonito-ms": {
                "slug": "bonito-ms",
                "nome": "Bonito",
                "uf": "MS",
                "regiao": "centro-oeste",
                "capital": False,
                "populacao": 23_000,
            },
            "natal-rn": {
                "slug": "natal-rn",
                "nome": "Natal",
                "uf": "RN",
                "regiao": "nordeste",
                "capital": True,
                "populacao": 750_000,
            },
            "fortaleza-ce": {
                "slug": "fortaleza-ce",
                "nome": "Fortaleza",
                "uf": "CE",
                "regiao": "nordeste",
                "capital": True,
                "populacao": 2_400_000,
            },
        }
        cg_rss = {"city_slug": "campo-grande-ms", "tipo_coleta": "rss", "config_json": {"cidades": ["campo-grande-ms"]}}
        cg_domains = {
            "city_slug": "campo-grande-ms",
            "tipo_coleta": "gnews_rss",
            "config_json": {"domains": ["campograndenews.com.br"]},
        }
        nbs = lambda slug: ["centro", "jardim noroeste"] if slug == "campo-grande-ms" else []  # noqa: E731

        midiamax_footer = (
            "Possui dois assassinatos contra mulheres em 2010 Originalmente publicado em Homem que já matou "
            "duas mulheres é preso por tentativa de feminicídio em Aquidauana , Conteúdo original de Midiamax | "
            "Jornal de Campo Grande e Mato Grosso do Sul ."
        )
        self.assertIsNone(
            self.resolve(
                cg_rss,
                cities["campo-grande-ms"],
                "Homem que já matou duas mulheres é preso por tentativa de feminicídio em Aquidauana",
                cities,
                nbs,
                summary=midiamax_footer,
            )
        )
        self.assertIsNone(
            self.resolve(
                cg_rss,
                cities["campo-grande-ms"],
                "Chacina em Natal pode estar ligada a guerra entre facções criminosas",
                cities,
                nbs,
                summary="Na madrugada desta terça-feira, oito pessoas foram mortas a tiros",
            )
        )
        self.assertIsNone(
            self.resolve(
                cg_rss,
                cities["campo-grande-ms"],
                "Assalto no Centro de Três Lagoas deixa comerciante ferido",
                cities,
                nbs,
            )
        )
        self.assertIsNone(
            self.resolve(
                cg_domains,
                cities["campo-grande-ms"],
                "Preso suspeito de matar estudante de medicina em Ponta Porã",
                cities,
                nbs,
            )
        )
        self.assertIsNone(
            self.resolve(
                cg_rss,
                cities["campo-grande-ms"],
                "PF apreende carro com placas do Paraguai carregado com 1 tonelada de maconha em Naviraí",
                cities,
                nbs,
            )
        )
        self.assertIsNone(
            self.resolve(
                cg_rss,
                cities["campo-grande-ms"],
                "Inmet mantém aviso de grande perigo para tempestades na Região Sul",
                cities,
                nbs,
            )
        )
        # Matéria legítima de Campo Grande (mesmo com rodapé do Midiamax) continua em Campo Grande
        kept = self.resolve(
            cg_rss,
            cities["campo-grande-ms"],
            "Haitiano é baleado no pé ao sair de casa no Jardim Noroeste",
            cities,
            nbs,
            summary="A vítima pediu socorro Originalmente publicado em Midiamax | Jornal de Campo Grande.",
        )
        self.assertEqual(kept and kept["slug"], "campo-grande-ms")

        # Desempate por UF: "em Bonito" em um jornal do MS resolve para Bonito/MS (não Bonito/BA)
        from ingest_worker import other_city_cited

        cited = other_city_cited(
            "Assalto em Bonito assusta turistas",
            "Assalto em Bonito assusta turistas",
            cities["campo-grande-ms"],
            cities.values(),
        )
        self.assertEqual(cited and cited["slug"], "bonito-ms")

        # Bairro da própria cidade com nome de outro município (Nova Lima em Campo Grande != Nova Lima/MG)
        cities["nova-lima-mg"] = {
            "slug": "nova-lima-mg",
            "nome": "Nova Lima",
            "uf": "MG",
            "regiao": "sudeste",
            "capital": False,
            "populacao": 111_000,
        }

        def cg_nb_with_nova_lima(slug: str) -> list[str]:
            return ["centro", "jardim noroeste", "nova lima"] if slug == "campo-grande-ms" else []

        kept_nb = self.resolve(
            cg_rss,
            cities["campo-grande-ms"],
            "Adolescente é apreendido após furtar loja de celulares no Nova Lima",
            cities,
            cg_nb_with_nova_lima,
        )
        self.assertEqual(kept_nb and kept_nb["slug"], "campo-grande-ms")
        # Mas se trouxer UF diferente explícita ("Nova Lima/MG"), descarta
        self.assertIsNone(
            self.resolve(
                cg_rss,
                cities["campo-grande-ms"],
                "Operação prende suspeito em Nova Lima/MG",
                cities,
                cg_nb_with_nova_lima,
            )
        )


class AffectedNeighbourhoodTests(unittest.TestCase):
    # (normalizado, exibição), do maior para o menor, como o geocodificador entrega
    ENTRIES = sorted(
        [
            ("jardim america", "Jardim América"),
            ("america", "América"),
            ("centro", "Centro"),
            ("bahia", "Bahia"),
            ("vila operaria", "Vila Operária"),
            ("zona 7", "Zona 07"),
            ("zona 07", "Zona 07"),
            ("sao francisco", "São Francisco"),
            ("campo grande", "Campo Grande"),
            ("bom retiro", "Bom Retiro"),
        ],
        key=lambda e: len(e[0]),
        reverse=True,
    )

    def extract(self, text: str) -> list[str]:
        from ingest_worker import extract_affected_neighbourhoods

        return extract_affected_neighbourhoods(text, self.ENTRIES, city_name="Campo Grande")

    def test_listed_neighbourhoods_come_out_in_order_and_once(self) -> None:
        text = (
            "A Sanepar informa que a manutenção afeta o abastecimento nos bairros Jardim América, Vila Operária, "
            "São Francisco e Zona 7. Moradores do Jardim América devem economizar."
        )
        self.assertEqual(self.extract(text), ["Jardim América", "Vila Operária", "São Francisco", "Zona 07"])

    def test_streets_generic_words_and_related_stories_are_ignored(self) -> None:
        text = (
            "Equipes trabalham na Rua Bahia, perto do Centro de Saúde, e no centro da cidade de Campo Grande. "
            "Afeta o Bom Retiro. Leia também: falta de luz no Centro"
        )
        self.assertEqual(self.extract(text), ["Bom Retiro"])

    def test_state_name_is_not_a_neighbourhood(self) -> None:
        from ingest_worker import extract_affected_neighbourhoods

        entries = [("santa catarina", "Santa Catarina"), ("trindade", "Trindade"), ("centro", "Centro")]
        text = "Queda de energia na UFSC, na Trindade, interrompe prova em Santa Catarina; Centro também ficou sem luz"
        self.assertEqual(extract_affected_neighbourhoods(text, entries, "Florianópolis"), ["Trindade", "Centro"])

    def test_uppercase_lists_count(self) -> None:
        self.assertEqual(self.extract("BAIRROS AFETADOS: CENTRO, BOM RETIRO"), ["Centro", "Bom Retiro"])


class RotationTests(unittest.TestCase):
    def test_hourly_sources_always_run(self) -> None:
        src = {"city_slug": "maringa-pr", "config_json": {}}
        self.assertTrue(all(source_in_rotation(src, h) for h in range(24)))

    def test_rotating_source_runs_once_every_n_hours(self) -> None:
        src = {"city_slug": "londrina-pr", "config_json": {"rotacao_horas": 3}}
        runs = [h for h in range(24) if source_in_rotation(src, h)]
        self.assertEqual(len(runs), 8)
        self.assertTrue(all(b - a == 3 for a, b in itertools.pairwise(runs)))


if __name__ == "__main__":
    unittest.main()
