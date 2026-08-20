# -*- coding: utf-8 -*-
from odoo.tests.common import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestLeadDedupe(TransactionCase):

    def setUp(self):
        super().setUp()
        self.service = self.env["ai.lead.dedupe.service"]
        self.existing = self.env["crm.lead"].create({
            "name": "Opportunity - Acme Inc",
            "partner_name": "Acme Inc",
            "website": "https://acme.example.com",
            "ai_dedupe_key": self.service.build_key({"website": "https://acme.example.com", "name": "Acme Inc"}),
        })

    def test_exact_domain_match_is_duplicate(self):
        candidate = {"name": "Acme Incorporated", "website": "https://acme.example.com"}
        match = self.service.find_duplicate(candidate)
        self.assertEqual(match.id, self.existing.id)

    def test_fuzzy_name_variant_is_duplicate(self):
        candidate = {"name": "Acme, Inc.", "website": "https://different-domain.example.com"}
        match = self.service.find_duplicate(candidate)
        self.assertEqual(match.id, self.existing.id)

    def test_unrelated_company_is_not_duplicate(self):
        candidate = {"name": "Totally Different Corp", "website": "https://tdc.example.com"}
        match = self.service.find_duplicate(candidate)
        self.assertFalse(match)

    def test_merge_group_keeps_richest_fields(self):
        other = self.env["crm.lead"].create({
            "name": "Opportunity - Acme Inc Variant",
            "partner_name": "Acme Inc Variant",
            "phone": "+1-555-0100",
        })
        survivor = self.service.merge_group(self.existing | other)
        self.assertEqual(survivor.phone, "+1-555-0100")
        self.assertFalse(other.active)
