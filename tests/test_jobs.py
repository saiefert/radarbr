#!/usr/bin/env python3
"""Testes unitários da camada Empregos e das travas de custo do LayeredGeocoder."""

from __future__ import annotations

import hashlib
import sys
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import ingest_jobs as jobs  # noqa: E402
from radarbr_lib import (  # noqa: E402
    LayeredGeocoder,
    _company_name_matches,
    normalize_text,
)


class FakeGeocoder(LayeredGeocoder):
    """Geocodificador em memória para testar regras de localização sem rede."""

    def __init__(self, neighborhoods: list[tuple[str, str, float, float]], company_hits: dict[str, dict] | None = None):
        super().__init__(sb=None, google_api_key="", enable_osm=False, dry_run=True)
        self._neighborhoods_by_city["maringa-pr"] = neighborhoods
        self._neighborhoods_by_city["campo-grande-ms"] = neighborhoods
        self._company_hits = company_hits or {}
        self.company_queries: list[tuple[str, str]] = []

    def geocode_company(self, city, company_name: str, unit_hint: str = "", allow_external: bool = True):
        if not allow_external:
            return None
        self.company_queries.append((company_name, unit_hint))
        key = normalize_text(f"{company_name} {unit_hint}".strip())
        if key in self._company_hits:
            return self._company_hits[key]
        key_base = normalize_text(company_name)
        return self._company_hits.get(key_base)


class JobsClassificationTests(unittest.TestCase):
    def test_classify_job_area_from_family_and_title_fallback(self) -> None:
        self.assertEqual(jobs.classify_job_area("varejo-loja", "Operador de Caixa"), "comercio_vendas")
        self.assertEqual(jobs.classify_job_area("logistica", "Motorista"), "operacoes_logistica")
        self.assertEqual(jobs.classify_job_area("dados-bi", "Analista de BI"), "tecnologia_dados")
        self.assertEqual(jobs.classify_job_area("saude", "Enfermeiro"), "saude")
        self.assertEqual(jobs.classify_job_area("outros", "Desenvolvedor Python Pleno"), "tecnologia_dados")
        self.assertEqual(jobs.classify_job_area("outros", "Auxiliar de Limpeza"), "atendimento_servicos")
        self.assertEqual(jobs.classify_job_area("outros", "Cargo Genérico X"), "outro_emprego")

    def test_classify_job_level_covers_aprendiz_estagio_inicio_experiencia_lideranca(self) -> None:
        self.assertEqual(
            jobs.classify_job_level("aprendiz", "Jovem Aprendiz Administrativo - Cocamar"),
            ("aprendiz_estagio", "Aprendiz"),
        )
        self.assertEqual(
            jobs.classify_job_level(None, "Menor Aprendiz Operador de Caixa"),
            ("aprendiz_estagio", "Aprendiz"),
        )
        self.assertEqual(
            jobs.classify_job_level("estágio", "Estagiário Financeiro"),
            ("aprendiz_estagio", "Estágio"),
        )
        self.assertEqual(
            jobs.classify_job_level(None, "Primeiro Emprego — Atendente"),
            ("inicio", "1º Emprego"),
        )
        self.assertEqual(
            jobs.classify_job_level("júnior", "Executivo de Vendas Jr."),
            ("inicio", "Júnior"),
        )
        self.assertEqual(
            jobs.classify_job_level("pleno", "Analista Fiscal Pleno"),
            ("experiencia", "Pleno"),
        )
        self.assertEqual(
            jobs.classify_job_level("gerente", "Gerente de Contas"),
            ("lideranca", "Liderança"),
        )

    def test_recruiter_and_multi_branch_detection(self) -> None:
        for rec in (
            "Jobbol",
            "FUNCIONAL RECURSOS",
            "RHF Talentos Campo Grande – Centro/",
            "GRUPO",
            "RHESERVA",
            "Confidencial",
        ):
            self.assertTrue(jobs.is_recruiter_or_aggregator(rec), f"Deveria detectar consultoria/agregador: {rec}")

        for emp in ("Cocamar", "Transpanorama Transportes", "DB1 Group", "Vitru Educação", "360 Contabilidade"):
            self.assertFalse(jobs.is_recruiter_or_aggregator(emp), f"Não deveria marcar empresa real como RH: {emp}")
            self.assertFalse(
                jobs.is_multi_branch_chain(emp), f"Não deveria marcar sede local como rede multi-loja: {emp}"
            )

        for chain in (
            "Pague Menos | Vagas em Farmácias",
            "CLAMED - Cia Latino Americana de Medicamentos",
            "Assaí Atacadista",
            "Magalu",
            "Lojas - GPA",
        ):
            self.assertTrue(jobs.is_multi_branch_chain(chain), f"Deveria detectar rede multi-loja: {chain}")

    def test_job_matches_city_rejects_wrong_uf_or_generic_brazil(self) -> None:
        maringa = {"slug": "maringa-pr", "nome": "Maringá", "uf": "PR"}
        self.assertTrue(
            jobs.job_matches_city({"uf": "PR", "location": "Maringá, Paraná, Brazil", "title": "Vendedor"}, maringa)
        )
        self.assertFalse(jobs.job_matches_city({"uf": "SP", "location": "Maringá, SP", "title": "Vendedor"}, maringa))
        self.assertFalse(jobs.job_matches_city({"uf": None, "location": "Brazil", "title": "Dev Remoto"}, maringa))


class JobsGeolocationPolicyTests(unittest.TestCase):
    def setUp(self) -> None:
        self.maringa = {
            "slug": "maringa-pr",
            "nome": "Maringá",
            "uf": "PR",
            "lat": -23.420999,
            "lng": -51.933056,
            "timezone": "America/Sao_Paulo",
        }
        self.neighborhoods = [
            ("coronel antonino", "Coronel Antonino", -20.422, -54.599),
            ("maringa", "Maringa", -23.421, -51.933),
            ("zona 01", "Zona 01", -23.425, -51.938),
            ("zona 1", "Zona 01", -23.425, -51.938),
        ]

    def test_recruiter_without_bairro_never_geocodes_company_and_goes_to_city_card(self) -> None:
        geo = FakeGeocoder(self.neighborhoods)
        memo: dict = {}
        occ = jobs.build_job_occurrence(
            {
                "id": 1001,
                "title": "Operador de Produção",
                "company": "FUNCIONAL RECURSOS",
                "location": "Maringá, PR",
                "uf": "PR",
                "work_model": "presencial",
                "family": "industria",
                "url": "https://exemplo.com/vaga/1001",
            },
            self.maringa,
            geo,
            memo,
            date(2026, 12, 2),
        )
        assert occ is not None
        self.assertEqual(geo.company_queries, [])
        self.assertEqual(occ["precisao"], "cidade")
        self.assertTrue(occ["extra_json"]["via_consultoria"])
        self.assertTrue(occ["extra_json"]["local_a_confirmar"])
        self.assertEqual(occ["data_fim_local"], "2026-12-16")

    def test_recruiter_with_explicit_bairro_pins_to_bairro_without_geocoding_agency(self) -> None:
        geo = FakeGeocoder(self.neighborhoods)
        occ = jobs.build_job_occurrence(
            {
                "id": 1002,
                "title": "Auxiliar Administrativo — Zona 01 Maringá",
                "company": "RHF Talentos",
                "location": "Maringá, PR",
                "uf": "PR",
                "work_model": "presencial",
                "family": "administrativo",
                "url": "https://exemplo.com/vaga/1002",
            },
            self.maringa,
            geo,
            {},
            date(2026, 12, 2),
        )
        assert occ is not None
        self.assertEqual(geo.company_queries, [])
        self.assertEqual(occ["precisao"], "bairro")
        self.assertEqual(occ["bairro"], "Zona 01")
        self.assertFalse(occ["extra_json"]["local_a_confirmar"])

    def test_multi_branch_without_unit_never_guesses_store(self) -> None:
        geo = FakeGeocoder(self.neighborhoods)
        occ = jobs.build_job_occurrence(
            {
                "id": 1003,
                "title": "Atendente de Farmácia - Maringá/PR",
                "company": "Pague Menos | Vagas em Farmácias",
                "location": "Maringá, PR",
                "uf": "PR",
                "work_model": "presencial",
                "family": "varejo-loja",
                "url": "https://exemplo.com/vaga/1003",
            },
            self.maringa,
            geo,
            {},
            date(2026, 12, 2),
        )
        assert occ is not None
        self.assertEqual(geo.company_queries, [])
        self.assertEqual(occ["precisao"], "cidade")
        self.assertEqual(occ["bairro"], "")
        self.assertTrue(occ["extra_json"]["multi_unidade"])
        self.assertTrue(occ["extra_json"]["local_a_confirmar"])

    def test_real_company_is_geocoded_once_across_multiple_jobs(self) -> None:
        geo = FakeGeocoder(
            self.neighborhoods,
            company_hits={
                "cocamar": {
                    "lat": -23.431,
                    "lng": -51.965,
                    "precisao": "rua",
                    "geo_fonte": "google",
                    "endereco": "Estr. Osvaldo de Moraes Corrêa, 1000",
                }
            },
        )
        memo: dict = {}
        for jid in (2001, 2002, 2003):
            occ = jobs.build_job_occurrence(
                {
                    "id": jid,
                    "title": f"Vaga {jid} - Cocamar",
                    "company": "Cocamar",
                    "location": "Maringá, PR",
                    "uf": "PR",
                    "work_model": "presencial",
                    "family": "logistica",
                    "url": f"https://cocamar.gupy.io/jobs/{jid}",
                },
                self.maringa,
                geo,
                memo,
                date(2026, 12, 2),
            )
            assert occ is not None
            self.assertEqual(occ["precisao"], "rua")
            self.assertEqual(occ["endereco"], "Estr. Osvaldo de Moraes Corrêa, 1000")
        # 3 vagas na mesma empresa -> apenas 1 chamada ao geocodificador
        self.assertEqual(len(geo.company_queries), 1)

    def test_subsidiary_prefix_in_title_geocodes_plant_first_with_parent_fallback(self) -> None:
        botucatu = {
            "slug": "botucatu-sp",
            "nome": "Botucatu",
            "uf": "SP",
            "lat": -22.8858,
            "lng": -48.445,
            "timezone": "America/Sao_Paulo",
        }
        geo = FakeGeocoder(
            [],
            company_hits={
                "tecglass": {
                    "lat": -22.899,
                    "lng": -48.472,
                    "precisao": "rua",
                    "geo_fonte": "google",
                    "endereco": "Rod. Alcides Soares, km 2 - Botucatu, SP",
                },
                "grupo caio": {
                    "lat": -22.871,
                    "lng": -48.461,
                    "precisao": "rua",
                    "geo_fonte": "google",
                    "endereco": "Rod. Marechal Rondon, km 252 - Botucatu, SP",
                },
            },
        )
        geo._neighborhoods_by_city["botucatu-sp"] = []
        memo: dict = {}

        # Tecglass encontrada diretamente -> ganha o endereço próprio da fábrica
        occ_tec = jobs.build_job_occurrence(
            {
                "id": 12890664,
                "title": "Tecglass Botucatu - Ajudante de Produção",
                "company": "Grupo Caio",
                "location": "Botucatu, SP",
                "uf": "SP",
                "work_model": "presencial",
                "family": "industria",
                "url": "https://grupocaio.gupy.io/jobs/12890664",
            },
            botucatu,
            geo,
            memo,
            date(2026, 12, 2),
        )
        assert occ_tec is not None
        self.assertEqual(occ_tec["precisao"], "rua")
        self.assertEqual(occ_tec["endereco"], "Rod. Alcides Soares, km 2 - Botucatu, SP")
        self.assertEqual(occ_tec["local_nome"], "Tecglass (Grupo Caio)")
        self.assertEqual(occ_tec["extra_json"]["unidade"], "Tecglass")

        # Subsidiária sem hit -> faz fallback para a empresa-mãe (Grupo Caio)
        occ_fb = jobs.build_job_occurrence(
            {
                "id": 12962424,
                "title": "Fiberbus Botucatu - Analista da Qualidade Jr.",
                "company": "Grupo Caio",
                "location": "Botucatu, SP",
                "uf": "SP",
                "work_model": "presencial",
                "family": "industria",
                "url": "https://grupocaio.gupy.io/jobs/12962424",
            },
            botucatu,
            geo,
            memo,
            date(2026, 12, 2),
        )
        assert occ_fb is not None
        self.assertEqual(occ_fb["precisao"], "rua")
        self.assertEqual(occ_fb["endereco"], "Rod. Marechal Rondon, km 252 - Botucatu, SP")

        # Prefixo de cargo ou igual à empresa não vira subsidiária
        self.assertEqual(jobs.extract_subsidiary_hint("Vendedor Botucatu - Loja Centro", "Botucatu", "Acme"), "")
        self.assertEqual(
            jobs.extract_subsidiary_hint("Caio Botucatu - Assistente Social", "Botucatu", "Grupo Caio"), ""
        )
        self.assertEqual(jobs.extract_unit_hint("Repositor Loja Perecíveis - Botucatu", "Botucatu"), "")

    def test_global_prioritization_geocodes_high_volume_interior_before_single_job_capital(self) -> None:
        sp = {
            "slug": "sao-paulo-sp",
            "nome": "São Paulo",
            "uf": "SP",
            "capital": True,
            "populacao": 11450000,
            "lat": -23.55,
            "lng": -46.63,
        }
        botucatu = {
            "slug": "botucatu-sp",
            "nome": "Botucatu",
            "uf": "SP",
            "capital": False,
            "populacao": 145000,
            "lat": -22.88,
            "lng": -48.44,
        }
        geo = FakeGeocoder(
            [],
            company_hits={
                "grupo caio": {
                    "lat": -22.871,
                    "lng": -48.461,
                    "precisao": "rua",
                    "geo_fonte": "google",
                    "endereco": "Rod. Marechal Rondon",
                },
                "padaria pequena": {
                    "lat": -23.551,
                    "lng": -46.631,
                    "precisao": "rua",
                    "geo_fonte": "google",
                    "endereco": "Rua A",
                },
            },
        )
        geo._neighborhoods_by_city["sao-paulo-sp"] = []
        geo._neighborhoods_by_city["botucatu-sp"] = []
        geo.enable_osm = True
        geo.max_osm_calls_per_run = 1  # orçamento para apenas 1 empresa

        def fake_geocode(city, company_name, unit_hint="", allow_external=True):
            if not allow_external:
                return None
            geo.osm_calls_used += 1
            geo.company_queries.append((city["slug"], company_name))
            return geo._company_hits.get(normalize_text(company_name))

        geo.geocode_company = fake_geocode
        memo: dict = {}
        sp_jobs = [{"id": 1, "title": "Atendente", "company": "Padaria Pequena", "work_model": "presencial"}]
        bot_jobs = [
            {"id": i, "title": "Analista", "company": "Grupo Caio", "work_model": "presencial"} for i in range(10, 15)
        ]
        attempted = jobs.prioritize_and_geocode_companies([(sp, sp_jobs), (botucatu, bot_jobs)], geo, memo)
        self.assertEqual(attempted, 1)
        # Mesmo com SP sendo capital e vindo antes na lista, Grupo Caio (5 vagas) vence Padaria Pequena (1 vaga)
        self.assertEqual(geo.company_queries, [("botucatu-sp", "Grupo Caio")])


class GeocoderCostProtectionTests(unittest.TestCase):
    def test_company_name_matches_rejects_unrelated_places(self) -> None:
        self.assertTrue(_company_name_matches("Transpanorama Transportes", "Transpanorama Transportes S/A"))
        self.assertTrue(_company_name_matches("DB1 Group", "DB1 Global Software"))
        self.assertFalse(_company_name_matches("Alumínio Perfileve", "Padaria Central Maringá"))

    def test_negative_cache_and_per_run_cap_stop_google_calls(self) -> None:
        city = {"slug": "maringa-pr", "nome": "Maringá", "uf": "PR", "lat": -23.42, "lng": -51.93}
        geo = LayeredGeocoder(
            sb=None,
            google_api_key="fake-key",
            google_monthly_cap=3500,
            max_google_calls_per_run=1,
            enable_osm=False,
            dry_run=False,
        )
        geo._neighborhoods_by_city["maringa-pr"] = []

        # Simula cache negativo salvo anteriormente para "Empresa Fantasma"
        q_norm = "maringa-pr|empresa|empresa fantasma|"
        q_hash = hashlib.sha256(q_norm.encode("utf-8")).hexdigest()
        geo._cache_mem[q_hash] = {
            "lat": 0.0,
            "lng": 0.0,
            "precisao": "cidade",
            "provider": "google",
            "location_type": "NOT_FOUND",
            "endereco_formatado": "",
            "updated_at": "",
        }
        with patch.object(geo, "_query_google_places_company") as mock_places:
            res = geo.geocode_company(city, "Empresa Fantasma")
            self.assertIsNone(res)
            mock_places.assert_not_called()
            self.assertEqual(geo.negative_cache_hits, 1)

        # Testa trava rígida por execução (max_google_calls_per_run=1)
        self.assertTrue(geo._can_call_google())
        geo.google_calls_used = 1
        self.assertFalse(geo._can_call_google())

    def test_unit_hints_from_parentheses_streets_hospitals_and_clean_names(self) -> None:
        self.assertEqual(jobs.clean_company_display("McDonald's Restaurante - Arcos Dorados"), "McDonald's")
        self.assertEqual(
            jobs.clean_company_display("DaVita Tratamento Renal - Apoio Administrativo no Cuidado ao Paciente"),
            "DaVita Tratamento Renal",
        )
        self.assertEqual(jobs.clean_company_display("Localiza&Co"), "Localiza")

        self.assertEqual(
            jobs.extract_unit_hint(
                "Atendente de Restaurante Ii ( Vila Santos Gomes - Campo Grande/ms)", "Campo Grande"
            ),
            "Vila Santos Gomes",
        )
        self.assertEqual(
            jobs.extract_unit_hint("Atendente de Restaurante ( Joquei Club - Campo Grande/ms)", "Campo Grande"),
            "Joquei Club",
        )
        self.assertEqual(
            jobs.extract_unit_hint("Gestor(a) de Unidade - Campo Grande/ms (rua Rui Barbosa)", "Campo Grande"),
            "Rua Rui Barbosa",
        )
        self.assertEqual(
            jobs.extract_unit_hint("Auxiliar Administrativo Atendimento Telefônico Hospital Proncor", "Campo Grande"),
            "Hospital Proncor",
        )
        self.assertEqual(
            jobs.extract_unit_hint("Açougueiro(a) - Loja Acrissul", "Campo Grande"),
            "Loja Acrissul",
        )
        # Ruído entre parênteses (modalidade/escala) não deve virar hint de local
        self.assertEqual(
            jobs.extract_unit_hint("Atendente (Presencial - Campo Grande/ms)", "Campo Grande"),
            "",
        )


if __name__ == "__main__":
    unittest.main()
