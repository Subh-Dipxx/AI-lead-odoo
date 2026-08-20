# -*- coding: utf-8 -*-

from odoo.tests.common import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestRagQueryFilters(TransactionCase):

    def setUp(self):
        super().setUp()
        self.rag = self.env["ai.rag.service"]
        self.job = self.env["ai.scrape.job"].create({
            "name": "RAG query filter fixture",
            "target_profile": "Software companies",
        })
        self.small = self._create_scraped_lead("Small SaaS", "Software / SaaS", 49)
        self.medium = self._create_scraped_lead("Medium SaaS", "Software / SaaS", 120)
        self.large = self._create_scraped_lead("Large SaaS", "Software / SaaS", 250)
        self.other = self._create_scraped_lead("Large Retail", "Retail", 500)
        self.manual = self.env["crm.lead"].create({
            "name": "Manual SaaS",
            "ai_industry": "Software / SaaS",
            "ai_employee_count": 500,
        })

    def _create_scraped_lead(self, name, industry, employee_count):
        return self.env["crm.lead"].create({
            "name": name,
            "partner_name": name,
            "ai_industry": industry,
            "ai_employee_count": employee_count,
            "ai_scrape_job_id": self.job.id,
        })

    def test_broad_query_returns_all_scraped_leads(self):
        leads = self.rag.retrieve("show leads", top_k=5)
        self.assertEqual(set(leads.ids), {self.small.id, self.medium.id, self.large.id, self.other.id})

    def test_industry_and_size_filters_scope_to_scraped_leads(self):
        self.assertEqual(
            set(self.rag.retrieve("SaaS companies", top_k=5).ids),
            {self.small.id, self.medium.id, self.large.id},
        )
        self.assertEqual(set(self.rag.retrieve("small companies", top_k=5).ids), {self.small.id})
        self.assertEqual(set(self.rag.retrieve("medium companies", top_k=5).ids), {self.medium.id})
        self.assertEqual(
            set(self.rag.retrieve("large companies", top_k=5).ids),
            {self.large.id, self.other.id},
        )
        self.assertEqual(set(self.rag.retrieve("large SaaS companies", top_k=5).ids), {self.large.id})

    def test_unsupported_hiring_query_does_not_add_a_structured_filter(self):
        domain, is_structured = self.rag._parse_lead_query("companies hiring developers")
        self.assertFalse(is_structured)
        self.assertEqual(domain, [])
