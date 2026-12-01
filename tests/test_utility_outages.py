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


def feature(rings: list, ini: str = "08/12/2026 08:00", fim: str = "08/12/2026 14:00",
            motivo: str = "MELHORIAS EM REDES (PROGRAMADA)", situacao: int = 1) -> dict:
    return {
        "attributes": {
            "man_protocolo": "123", "man_previsao_inicio": ini, "man_previsao_fim": fim,
            "man_normalizacao_previsao": "08/12/2026 18:00", "man_normalizacao_realizado": None,
            "man_situacao": situacao, "man_motivo": motivo, "loc_codigo": 1,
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
        self.assertTrue(uo.build_sanepar_row(f, INDEX, NOW)["titulo"].startswith("Falta d'água por manutenção emergencial"))

    def test_multi_year_works_and_old_stops_are_ignored(self) -> None:
        long_work = feature([square(1, 1, 2, 2, clockwise=True)], ini="27/08/2025 16:50", fim="27/08/2028 19:30")
        old = feature([square(1, 1, 2, 2, clockwise=True)], ini="20/11/2026 08:00", fim="20/11/2026 12:00")
        self.assertIsNone(uo.build_sanepar_row(long_work, INDEX, NOW))
        self.assertIsNone(uo.build_sanepar_row(old, INDEX, NOW))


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
