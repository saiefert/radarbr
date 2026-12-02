#!/usr/bin/env python3
"""Cortes de água das concessionárias: geometria (sem shapely), bairros afetados e montagem da ocorrência."""

from __future__ import annotations

import sys
import unittest
from datetime import datetime
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent.parent / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import ingest_utility_outages as uo  # noqa: E402


def square(x0: float, y0: float, x1: float, y1: float, clockwise: bool = False) -> list[list[float]]:
    ring = [[x0, y0], [x1, y0], [x1, y1], [x0, y1], [x0, y0]]
    return ring[::-1] if clockwise else ring


def geo(ring: list[list[float]]) -> dict:
    return {"type": "Polygon", "coordinates": [ring]}


CITY = {"slug": "curitiba-pr", "nome": "Curitiba", "uf": "PR"}
# Município 0..10 x 0..10; bairros: A (0..5) e B (5..10) lado a lado
INDEX = uo.AreaIndex(
    [CITY],
    {"curitiba-pr": geo(square(0, 0, 10, 10))},
    [
        {"city_slug": "curitiba-pr", "nome_exibicao": "Bairro A", "polygon_json": geo(square(0, 0, 5, 10))},
        {"city_slug": "curitiba-pr", "nome_exibicao": "Bairro B", "polygon_json": geo(square(5, 0, 10, 10))},
    ],
)
NOW = datetime(2026, 12, 1, 12, 0, tzinfo=uo.BRT)


def feature(
    rings: list,
    ini: str = "08/12/2026 08:00",
    fim: str = "08/12/2026 14:00",
    motivo: str = "MELHORIAS EM REDES (PROGRAMADA)",
    situacao: int = 1,
) -> dict:
    return {
        "attributes": {
            "man_protocolo": "123",
            "man_previsao_inicio": ini,
            "man_previsao_fim": fim,
            "man_normalizacao_previsao": "08/12/2026 18:00",
            "man_normalizacao_realizado": None,
            "man_situacao": situacao,
            "man_motivo": motivo,
            "loc_codigo": 1,
        },
        "geometry": {"rings": rings},
    }


class GeometryTests(unittest.TestCase):
    def test_esri_holes_are_attached_to_their_outer_ring(self) -> None:
        g = uo.esri_rings_to_geojson([square(0, 0, 10, 10, clockwise=True), square(4, 4, 6, 6)])
        self.assertEqual(g["type"], "Polygon")
        self.assertEqual(len(g["coordinates"]), 2)
        self.assertTrue(uo.geom_contains(g, 1, 1))
        self.assertFalse(uo.geom_contains(g, 5, 5))  # dentro do buraco

    def test_two_outer_rings_become_a_multipolygon(self) -> None:
        g = uo.esri_rings_to_geojson([square(0, 0, 1, 1, clockwise=True), square(5, 5, 6, 6, clockwise=True)])
        self.assertEqual(g["type"], "MultiPolygon")

    def test_simplify_keeps_shape_and_drops_redundant_points(self) -> None:
        ring = [[0, 0]] + [[i / 100, 0] for i in range(1, 100)] + [[1, 0], [1, 1], [0, 1], [0, 0]]
        simple = uo.simplify_geom(geo(ring))
        self.assertLessEqual(len(simple["coordinates"][0]), 6)
        self.assertTrue(uo.geom_contains(simple, 0.5, 0.5))


class LocateTests(unittest.TestCase):
    def test_area_across_two_neighbourhoods_lists_both_by_share(self) -> None:
        loc = INDEX.locate(geo(square(2, 2, 9, 4)))  # 3/7 em A, 4/7 em B
        self.assertEqual(loc["city"]["slug"], "curitiba-pr")
        self.assertEqual(loc["bairros"], ["Bairro B", "Bairro A"])
        self.assertTrue(uo.geom_contains(geo(square(2, 2, 9, 4)), loc["lng"], loc["lat"]))

    def test_border_sliver_does_not_count(self) -> None:
        loc = INDEX.locate(geo(square(1, 1, 5.05, 9)))  # 0,05 de 4,05 em B: raspão
        self.assertEqual(loc["bairros"], ["Bairro A"])

    def test_area_outside_covered_cities_is_skipped(self) -> None:
        self.assertIsNone(INDEX.locate(geo(square(20, 20, 22, 22))))


class SaneparRowTests(unittest.TestCase):
    def test_scheduled_stop_becomes_a_water_outage_with_affected_neighbourhoods(self) -> None:
        row = uo.build_sanepar_row(feature([square(2, 2, 9, 4, clockwise=True)]), INDEX, NOW)
        self.assertEqual(row["id"], "sanepar-123")
        self.assertEqual((row["escopo"], row["tipo"], row["origem"]), ("servicos", "falta_agua", "concessionaria"))
        self.assertEqual(row["titulo"], "Falta d'água programada em Bairro B e Bairro A")
        self.assertEqual(row["bairro"], "Bairro B")
        self.assertEqual(row["bairros_afetados"], ["Bairro B", "Bairro A"])
        self.assertEqual((row["data_local"], row["hora_local"]), ("2026-12-08", "08:00"))
        self.assertEqual((row["data_fim_local"], row["hora_fim_local"]), ("2026-12-08", "18:00"))
        self.assertEqual(row["data_hora_utc"], "2026-12-08T11:00:00Z")
        self.assertEqual(row["area_json"]["type"], "Polygon")

    def test_emergency_title(self) -> None:
        f = feature([square(1, 1, 2, 2, clockwise=True)], motivo="MANUTENCAO EM REDES (EMERGENCIAL)", situacao=2)
        self.assertTrue(
            uo.build_sanepar_row(f, INDEX, NOW)["titulo"].startswith("Falta d'água por manutenção emergencial")
        )

    def test_multi_year_works_and_old_stops_are_ignored(self) -> None:
        long_work = feature([square(1, 1, 2, 2, clockwise=True)], ini="27/08/2025 16:50", fim="27/08/2028 19:30")
        old = feature([square(1, 1, 2, 2, clockwise=True)], ini="20/11/2026 08:00", fim="20/11/2026 12:00")
        self.assertIsNone(uo.build_sanepar_row(long_work, INDEX, NOW))
        self.assertIsNone(uo.build_sanepar_row(old, INDEX, NOW))


CELESC_PAGE = """<pre>
  <strong>Bairro : ACORES - FNS<BR></strong>  <font color="green">Causa :  - PROG. - MANUTENC?O PREVENTIVA</font><BR>   <font color="blue">End.: R DAS BAUXITAS, a partir do numero 0 ate 500</font><BR>     Inicio: 03/12/2026 13:30           Final: 03/12/2026 17:30<BR>   <font color="blue">End.: R  JULIAO BENJAMIN DA LAPA, a partir do numero 0 ate 425</font><BR>     Inicio: 03/12/2026 13:30           Final: 03/12/2026 17:30<BR><HR><strong>Bairro : ARMACAO PANT SUL-FNS<BR></strong>  <font color="green">Causa :  - PROG. - MANUTENC?O PREVENTIVA</font><BR>   <font color="blue">End.: RD  FRANCISCO THOMAZ DOS SANTOS, a partir do numero 0 ate 5423</font><BR>     Inicio: 03/12/2026 13:30           Final: 03/12/2026 17:30<BR><HR><strong>Bairro : BARRA DA LAGOA - FNS<BR></strong>  <font color="green">Causa :  - ALTERAC?O PARA AMPLIAC?O</font><BR>   <font color="blue">End.: TV  ANTONIO JACINTO MARTINS, a partir do numero 135 ate 135</font><BR>     Inicio: 20/12/2026 12:00           Final: 20/12/2026 18:00<BR></pre>"""

FLORIPA = {"slug": "florianopolis-sc", "nome": "Florianópolis", "uf": "SC", "lat": -27.59, "lng": -48.54}
FLORIPA_BAIRROS = [
    {"display": "Armação do Pântano do Sul", "lat": -27.74, "lng": -48.51, "names": ["Armação do Pântano do Sul"]},
    {"display": "Pântano do Sul", "lat": -27.77, "lng": -48.51, "names": ["Pântano do Sul"]},
    {"display": "Açores", "lat": -27.78, "lng": -48.52, "names": ["Açores", "acores"]},
]


class CelescTests(unittest.TestCase):
    def test_neighbourhood_names_lose_city_codes_and_abbreviations(self) -> None:
        cases = {
            ("REAL PARQUE - S J", "São José"): "REAL PARQUE",
            ("AREA INDUSTRIAL LAG*", "Lages"): "AREA INDUSTRIAL",
            ("CENTRO-LAG*", "Lages"): "CENTRO",
            ("PALHOCA - CENTRO", "Palhoça"): "CENTRO",
            ("JD ELDORADO", "Palhoça"): "JARDIM ELDORADO",
            ("ARMACAO PANT SUL-FNS", "Florianópolis"): "ARMACAO PANT SUL",
        }
        for (raw, city), expected in cases.items():
            self.assertEqual(uo.clean_celesc_bairro(raw, city), expected, raw)

    def test_abbreviated_name_matches_the_full_neighbourhood(self) -> None:
        self.assertEqual(
            uo.match_neighbourhood("ARMACAO PANT SUL", FLORIPA_BAIRROS)["display"], "Armação do Pântano do Sul"
        )
        self.assertEqual(uo.match_neighbourhood("ACORES", FLORIPA_BAIRROS)["display"], "Açores")
        self.assertIsNone(uo.match_neighbourhood("AREIAS CAMPECHE", FLORIPA_BAIRROS))

    def test_same_cause_and_time_make_one_outage_with_all_neighbourhoods(self) -> None:
        entries = uo.parse_celesc(CELESC_PAGE, "Florianópolis")
        self.assertEqual(len(entries), 4)
        self.assertEqual(entries[0]["causa"], "manutenção preventiva")
        self.assertEqual(entries[0]["rua"], "R. das Bauxitas")
        rows = uo.build_celesc_rows(FLORIPA, entries, FLORIPA_BAIRROS, NOW)
        self.assertEqual(len(rows), 1)  # o de 20/12 está fora da janela de 7 dias
        row = rows[0]
        self.assertEqual(row["titulo"], "Desligamento programado de energia em Açores e Armação do Pântano do Sul")
        self.assertEqual(row["bairros_afetados"], ["Açores", "Armação do Pântano do Sul"])
        self.assertEqual(
            (row["tipo"], row["origem"], row["fonte_principal"]), ("falta_energia", "concessionaria", "Celesc")
        )
        self.assertEqual((row["hora_local"], row["hora_fim_local"]), ("13:30", "17:30"))
        self.assertEqual((row["lat"], row["precisao"]), (-27.78, "bairro"))
        self.assertIn("R. das Bauxitas (nº 0 a 500)", row["resumo"])
        self.assertEqual(row["id"], uo.build_celesc_rows(FLORIPA, entries, FLORIPA_BAIRROS, NOW)[0]["id"])  # id estável


class CancelledTests(unittest.TestCase):
    def test_future_outage_missing_from_the_source_is_removed(self) -> None:
        deleted = []

        class FakeSb:
            def get_all(self, path, order):
                self.path = path
                return [{"id": "celesc-a"}, {"id": "celesc-b"}]

            def request(self, path, method, prefer):
                deleted.append(path)

        sb = FakeSb()
        self.assertEqual(uo.remove_cancelled(sb, {"celesc-": {"celesc-a"}}, NOW), 1)
        self.assertIn("id=like.celesc-*", sb.path)
        self.assertIn("data_hora_utc=gt.2026-12-01T15:00:00Z", sb.path)  # só o que ainda não começou
        self.assertEqual(deleted, ["/rest/v1/occurrences?id=in.(celesc-b)"])

    def test_source_that_failed_is_left_alone(self) -> None:
        class FakeSb:
            def get_all(self, *a, **k):
                raise AssertionError("não deveria consultar")

        self.assertEqual(uo.remove_cancelled(FakeSb(), {}, NOW), 0)


class UpsertFallbackTests(unittest.TestCase):
    def test_rows_are_written_without_new_columns_before_the_schema_update(self) -> None:
        calls = []

        class FakeSb:
            def upsert(self, table, conflict, rows):
                calls.append(rows)
                if any("bairros_afetados" in r for r in rows):
                    raise RuntimeError("Supabase HTTP 400: Could not find the 'bairros_afetados' column")

        uo.upsert_rows(FakeSb(), [{"id": "x", "bairros_afetados": ["A"], "area_json": {}}])
        self.assertEqual(calls[-1], [{"id": "x"}])


if __name__ == "__main__":
    unittest.main()
