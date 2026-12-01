#!/usr/bin/env python3
"""Motor local de localização: rua/rodovia e bairro extraídos do texto, sem LLM."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent.parent / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from location_engine import extract_address, find_neighborhood  # noqa: E402

# (nome_normalizado, exibição, lat, lng), do mais longo ao mais curto, como o geocodificador entrega
ENTRIES = sorted(
    [
        ("jardim alvorada", "Jardim Alvorada", -23.40, -51.95),
        ("zona 7", "Zona 7", -23.41, -51.93),
        ("zona 10", "Zona 10", -23.42, -51.94),
        ("centro", "Centro", -23.42, -51.93),
        ("vila operaria", "Vila Operária", -23.43, -51.92),
    ],
    key=lambda e: len(e[0]),
    reverse=True,
)


class ExtractAddressTests(unittest.TestCase):
    def test_street_with_number(self) -> None:
        self.assertEqual(
            extract_address("Homem é baleado na Avenida Duque de Caxias, 1200, em Maringá"),
            "Avenida Duque de Caxias, 1200",
        )

    def test_abbreviation_and_corner(self) -> None:
        self.assertEqual(
            extract_address("Colisão na Av. Brasil esquina com a Rua Néo Alves Martins deixa feridos"),
            "Av. Brasil com Rua Néo Alves Martins",
        )

    def test_highway_with_km(self) -> None:
        self.assertEqual(extract_address("Acidente na BR-376, km 180, deixa um morto"), "BR-376, km 180")

    def test_title_first_then_body(self) -> None:
        self.assertEqual(
            extract_address("Motociclista morre em acidente", "", "O acidente ocorreu na Rua Pioneiro Alcides Araújo."),
            "Rua Pioneiro Alcides Araújo",
        )

    def test_stops_at_sentence_end(self) -> None:
        self.assertEqual(
            extract_address("Disparo atinge homem na Praça Central de Ibaté. A Prefeitura apura o caso"),
            "Praça Central de Ibaté",
        )
        self.assertEqual(extract_address("Batida na Av. Dr. Gastão Vidigal deixa feridos"), "Av. Dr. Gastão Vidigal")

    def test_lowercase_rua_is_not_an_address(self) -> None:
        self.assertEqual(extract_address("Moradores de rua recebem doações no inverno"), "")


class FindNeighborhoodTests(unittest.TestCase):
    def test_title_match(self) -> None:
        self.assertEqual(find_neighborhood(ENTRIES, "Homem é preso no Jardim Alvorada")[0], "Jardim Alvorada")

    def test_zona_7_is_not_zona_10(self) -> None:
        self.assertEqual(find_neighborhood(ENTRIES, "Furto de moto na Zona 10")[0], "Zona 10")

    def test_body_needs_capital_letter(self) -> None:
        self.assertIsNone(find_neighborhood(ENTRIES, "Polícia prende suspeito", "", "ele estava na vila operaria de um amigo"))
        self.assertEqual(
            find_neighborhood(ENTRIES, "Polícia prende suspeito", "", "Ele foi abordado na Vila Operária.")[0],
            "Vila Operária",
        )

    def test_abbreviations(self) -> None:
        self.assertEqual(find_neighborhood(ENTRIES, "Homem é baleado no Jd. Alvorada")[0], "Jardim Alvorada")
        self.assertEqual(find_neighborhood(ENTRIES, "Furto em residência na Vl Operária")[0], "Vila Operária")

    def test_one_typo_in_long_name(self) -> None:
        self.assertEqual(find_neighborhood(ENTRIES, "Tiroteio no Jardim Alvorda assusta moradores")[0], "Jardim Alvorada")

    def test_short_name_typo_is_not_accepted(self) -> None:
        # "Zona 8" não existe no dicionário: não pode virar "Zona 7" por 1 letra de diferença
        self.assertIsNone(find_neighborhood(ENTRIES, "Assalto na Zona 8"))

    def test_generic_centro_de_is_ignored(self) -> None:
        self.assertIsNone(find_neighborhood(ENTRIES, "Detento foge do Centro de Detenção Provisória"))
        self.assertEqual(find_neighborhood(ENTRIES, "Assalto a farmácia no Centro")[0], "Centro")


if __name__ == "__main__":
    unittest.main()
