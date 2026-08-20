# -*- coding: utf-8 -*-
from datetime import datetime, timedelta

from odoo.tests.common import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestLeadScoring(TransactionCase):

    def setUp(self):
        super().setUp()
        self.service = self.env["ai.lead.scoring.service"]
        icp = self.env["ir.config_parameter"].sudo()
        icp.set_param("ai_lead_gen.weight_industry", "30")
        icp.set_param("ai_lead_gen.weight_size", "25")
        icp.set_param("ai_lead_gen.weight_engagement", "30")
        icp.set_param("ai_lead_gen.weight_recency", "15")

    def test_strong_lead_scores_high(self):
        values = {
            "industry": "SaaS",
            "employee_count": 120,
            "engagement_signals": ["visited_pricing", "downloaded_whitepaper", "job_post_developer"],
            "scrape_timestamp": datetime.now(),
        }
        score, breakdown = self.service.compute_score(values, target_industry="SaaS")
        self.assertGreaterEqual(score, 75)
        self.assertEqual(self.service.score_band(score), "hot")
        self.assertIn("industry", breakdown)
        self.assertIn("reason", breakdown["industry"])

    def test_stale_weak_lead_scores_low(self):
        values = {
            "industry": "Retail",
            "employee_count": 3,
            "engagement_signals": [],
            "scrape_timestamp": datetime.now() - timedelta(days=60),
        }
        score, _ = self.service.compute_score(values, target_industry="SaaS", target_size_range=(50, 500))
        self.assertLess(score, 45)
        self.assertEqual(self.service.score_band(score), "cold")

    def test_weights_affect_total(self):
        values = {
            "industry": "SaaS",
            "employee_count": 120,
            "engagement_signals": [],
            "scrape_timestamp": datetime.now(),
        }
        score_default, _ = self.service.compute_score(values, target_industry="SaaS")

        icp = self.env["ir.config_parameter"].sudo()
        icp.set_param("ai_lead_gen.weight_engagement", "0")
        icp.set_param("ai_lead_gen.weight_industry", "70")
        score_reweighted, _ = self.service.compute_score(values, target_industry="SaaS")

        self.assertNotEqual(score_default, score_reweighted)

    def test_next_action_hot_lead_calls_now(self):
        action, reason = self.service.next_action(90, last_touch_days=5)
        self.assertEqual(action, "call_now")
        self.assertTrue(reason)
