#!/usr/bin/env python3
"""Testes do coletor do empregos.maringa.com (parsing HTML, áreas e uso do bairro informado)."""

from __future__ import annotations

import sys
import unittest
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))

import ingest_jobs as jobs  # noqa: E402
import ingest_maringacom_jobs as mc  # noqa: E402
from test_jobs import FakeGeocoder  # noqa: E402

BASE = "https://empregos.maringa.com"


def _card(job_id: str, slug: str, city: str = "maringa") -> str:
    return (
        f'<div class="card card-anuncio" data-id="{job_id}" id="id-{job_id}">'
        f'<a href="{BASE}/vaga-emprego/{job_id}/{slug}/{city}/pr" data-anuncio="{job_id}"> Entrar </a></div>'
    )


LISTING_HTML = (
    _card("596966", "auxiliar-de-empresa-de-chaveiro")
    + _card("597015", "vendedora-de-pecas")
    + _card("596966", "auxiliar-de-empresa-de-chaveiro")  # destaque repetido
    + _card("590001", "vendedor", city="marialva")
    + '<a class="page-link rounded" href="/?estado=PR&amp;cidade=Maring%C3%A1&amp;vagas-de-emprego=2"'
    ' aria-label="Próxima">›</a>'
    '<a class="page-link rounded" href="/?estado=PR&amp;cidade=Maring%C3%A1&amp;vagas-de-emprego=13"'
    ' aria-label="Última">»</a>'
)


def _job_page(
    *,
    title: str = "Auxiliar de Faturamento",
    company: str | None = "Mandacaru Embalagens",
    bairro: str | None = "Vila Santa Izabel",
    salario: str = "A combinar",
    area: str = "Vendas",
    extra_fields: str = "",
    ld_override: str | None = None,
) -> str:
    org = (
        f'"hiringOrganization": {{ "@type":"Organization", "name": "{company}", "logo": "x.jpg" }},' if company else ""
    )
    ld = ld_override or (
        '{ "@context": "https:\\/\\/schema.org", "@type":"JobPosting",'
        f' "url": "{BASE}/vaga-emprego/539499/auxiliar-de-faturamento/maringa/pr",'
        f' "title":"{title}", "validThrough": "2026-12-31T16:20:53-03:00",'
        ' "description":"Rotinas de faturamento.",'
        f" {org}"
        ' "datePosted":"2026-11-26", "employmentType": "FULL_TIME" }'
    )
    bairro_div = f'<div class="col-12 mt-3"><b>Bairro</b>: {bairro}</div>' if bairro else ""
    return (
        f"<html><head><title>{title} em Maringá | #539499 | Maringa.Com</title>"
        f'<script type="application/ld+json">{ld}</script></head><body><div class="row">'
        '<div class="col-12"><b>Descrição</b>:</div><div class="col-12 quebrar-linha pl-4">Texto<br /> da vaga</div>'
        f"{extra_fields}"
        f'<div class="col-12 mt-3"><b>Área</b>: {area}</div>'
        '<div class="col-12 mt-3"><b>Escolaridade</b>: Ensino Médio </div>'
        f'<div class="col-12 mt-3"><b>Faixa Salarial</b>: {salario} </div>'
        '<div class="col-12 mt-3"><b>Cidade - UF</b>: Maringá - PR</div>'
        f"{bairro_div}"
        '<div class="col-12 mt-3"> <b>Utiliza o Maringa.Com:</b> Há 06 anos </div>'
        '<div class="col-12 mt-3"><b>Republicado em</b>: 26/11/2026 <span class="ml-2">16:20 </span> </div>'
        "</div></body></html>"
    )


JOB_URL = f"{BASE}/vaga-emprego/539499/auxiliar-de-faturamento/maringa/pr"


class ListingParserTests(unittest.TestCase):
    def test_listing_dedups_featured_cards_and_reads_last_page(self) -> None:
        listed, last_page = mc.parse_listing(LISTING_HTML)
        self.assertEqual([j["id"] for j in listed], ["596966", "597015", "590001"])
        self.assertEqual(listed[0]["url"], f"{BASE}/vaga-emprego/596966/auxiliar-de-empresa-de-chaveiro/maringa/pr")
        self.assertEqual(listed[2]["city_seg"], "marialva")
        self.assertEqual(listed[0]["uf"], "PR")
        self.assertEqual(last_page, 13)

    def test_listing_url_skips_page_param_on_first_page(self) -> None:
        client = mc.MaringaComClient()
        self.assertNotIn("vagas-de-emprego", client.listing_url("Maringá", "PR", 1))
        self.assertIn("vagas-de-emprego=3", client.listing_url("Maringá", "PR", 3))
        self.assertIn("cidade=Maring%C3%A1", client.listing_url("Maringá", "PR", 3))


class JobPageParserTests(unittest.TestCase):
    def test_extracts_json_ld_and_labeled_fields(self) -> None:
        parsed = mc.parse_job_page(
            _job_page(extra_fields='<div class="col-12 mt-3"><b>Desejo candidato com experiência</b></div>'),
            JOB_URL,
        )
        assert parsed is not None
        self.assertEqual(parsed["id"], "539499")
        self.assertEqual(parsed["title"], "Auxiliar de Faturamento")
        self.assertEqual(parsed["company"], "Mandacaru Embalagens")
        self.assertEqual(parsed["bairro"], "Vila Santa Izabel")
        self.assertEqual(parsed["area_site"], "Vendas")
        self.assertEqual(parsed["escolaridade"], "Ensino Médio")
        self.assertEqual(parsed["salario"], "")  # "A combinar" não vira salário
        self.assertEqual(parsed["experiencia"], "com")
        self.assertEqual(parsed["published_at"], "2026-11-26T16:20:00-03:00")
        self.assertEqual(parsed["valid_through"], "2026-12-31")
        self.assertEqual(parsed["cidade_uf"], "Maringá - PR")

    def test_confidential_job_without_org_and_without_bairro(self) -> None:
        parsed = mc.parse_job_page(_job_page(company=None, bairro=None, salario="R$ 2.294,18"), JOB_URL)
        assert parsed is not None
        self.assertEqual(parsed["company"], "")
        self.assertEqual(parsed["bairro"], "")
        self.assertEqual(parsed["salario"], "R$ 2.294,18")

    def test_broken_json_ld_falls_back_to_regex(self) -> None:
        broken = (
            '{ "@type":"JobPosting", "title":"Chapeiro", "description":"diz "olá" e quebra o JSON",'
            ' "hiringOrganization": { "@type":"Organization", "name": "Marco&#039;s Padaria" },'
            ' "datePosted":"2026-12-02", "validThrough": "2027-01-06T10:00:00-03:00" }'
        )
        parsed = mc.parse_job_page(_job_page(ld_override=broken), JOB_URL)
        assert parsed is not None
        self.assertEqual(parsed["title"], "Chapeiro")
        self.assertEqual(parsed["company"], "Marco's Padaria")
        self.assertEqual(parsed["valid_through"], "2027-01-06")

    def test_page_without_title_is_rejected(self) -> None:
        self.assertIsNone(mc.parse_job_page("<html><body>Página não encontrada</body></html>", JOB_URL))


class AreaAndConversionTests(unittest.TestCase):
    def test_site_area_mapping_with_title_fallback(self) -> None:
        self.assertEqual(mc.map_site_area("Saúde, Trat.Terapêuticos e Hospitalar", "Recepcionista"), "saude")
        self.assertEqual(mc.map_site_area("Comércio Varejista, Atacadista e Distribuição", "X"), "comercio_vendas")
        self.assertEqual(mc.map_site_area("Informática, TI, Internet e Telecomunicação", "X"), "tecnologia_dados")
        self.assertEqual(mc.map_site_area("Serviços", "Auxiliar de Limpeza"), "atendimento_servicos")
        self.assertEqual(mc.map_site_area("Serviços", "Auxiliar de Empresa de Chaveiro"), "atendimento_servicos")
        self.assertEqual(mc.map_site_area("Setor Público e ONG´s", "Cargo X"), "outro_emprego")
        self.assertEqual(mc.map_site_area("", "Motorista Truck"), "operacoes_logistica")
        # Todos os rótulos do site têm entrada no mapa
        self.assertEqual(len(mc.SITE_AREA_TO_JOB_TIPO), 34)

    def test_to_portal_job_caps_validity_and_flags_local_agency(self) -> None:
        parsed = mc.parse_job_page(_job_page(company="Proe Maringá", bairro="Centro"), JOB_URL)
        assert parsed is not None
        job = mc.to_portal_job(parsed, date(2026, 12, 2))
        self.assertEqual(job["id"], "mc539499")
        self.assertEqual(job["valid_until"], "2026-12-05")  # hoje + 3: renovado a cada coleta
        self.assertTrue(job["via_consultoria"])
        self.assertEqual(job["origin_domain"], "empregos.maringa.com")

        late = dict(parsed, valid_through="2026-12-03")
        self.assertEqual(mc.to_portal_job(late, date(2026, 12, 2))["valid_until"], "2026-12-03")

    def test_outsourcing_companies_count_as_recruiters(self) -> None:
        self.assertTrue(jobs.is_recruiter_or_aggregator("Exclusiva Terceirizações e Temporários"))
        self.assertFalse(jobs.is_recruiter_or_aggregator("Mandacaru Embalagens"))


class BairroFieldPolicyTests(unittest.TestCase):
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
            ("vila santa izabel", "Vila Santa Izabel", -23.41, -51.95),
            ("zona 04", "Zona 04", -23.43, -51.94),
            ("zona 4", "Zona 04", -23.43, -51.94),
            ("zona 06", "Zona 06", -23.40, -51.92),
            ("zona 6", "Zona 06", -23.40, -51.92),
            ("centro", "Centro", -23.42, -51.93),
        ]

    def _occ(self, company: str, bairro: str, title: str = "Auxiliar de Faturamento") -> dict:
        parsed = mc.parse_job_page(_job_page(title=title, company=company, bairro=bairro), JOB_URL)
        assert parsed is not None
        occ = jobs.build_job_occurrence(
            mc.to_portal_job(parsed, date(2026, 12, 2)),
            self.maringa,
            FakeGeocoder(self.neighborhoods),
            {},
            date(2026, 12, 2),
        )
        assert occ is not None
        return occ

    def test_local_company_is_pinned_to_informed_bairro(self) -> None:
        occ = self._occ("Mandacaru Embalagens", "Vila Santa Izabel")
        self.assertEqual(occ["precisao"], "bairro")
        self.assertEqual(occ["bairro"], "Vila Santa Izabel")
        self.assertEqual((occ["lat"], occ["lng"]), (-23.41, -51.95))
        self.assertEqual(occ["id"], "job-maringa-pr-mc539499")
        self.assertEqual(occ["fonte_principal"], "empregos.maringa.com")
        self.assertEqual(occ["tipo"], "comercio_vendas")
        self.assertEqual(occ["data_fim_local"], "2026-12-05")
        self.assertEqual(occ["extra_json"]["escolaridade"], "Ensino Médio")
        self.assertEqual(occ["extra_json"]["bairro_fonte"], "Vila Santa Izabel")

    def test_recruiter_and_agency_bairro_is_their_office_not_the_job(self) -> None:
        for company in ("Enjoy RH", "Proe Maringá", "Exclusiva Terceirizações e Temporários"):
            occ = self._occ(company, "Centro")
            self.assertEqual(occ["precisao"], "cidade", company)
            self.assertEqual(occ["bairro"], "", company)
            self.assertTrue(occ["extra_json"]["local_a_confirmar"], company)

    def test_multi_branch_chain_ignores_headquarters_bairro(self) -> None:
        occ = self._occ("Grupo Amigão", "Zona 06", title="Açougueiro(a)")
        self.assertEqual(occ["precisao"], "cidade")
        self.assertEqual(occ["bairro"], "")

    def test_bairro_in_title_still_wins_for_recruiters(self) -> None:
        occ = self._occ("Enjoy RH", "Centro", title="Assistente de Almoxarife - Zona 04")
        self.assertEqual(occ["precisao"], "bairro")
        self.assertEqual(occ["bairro"], "Zona 04")


if __name__ == "__main__":
    unittest.main()
