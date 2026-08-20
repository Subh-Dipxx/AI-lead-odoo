# -*- coding: utf-8 -*-
from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    """Central place for configuration settings:
    API keys, scrape sources/rate limit, and scoring weights.
    """
    _inherit = "res.config.settings"

    # --- AI / RAG provider ---------------------------------------------
    ai_lead_gen_openai_api_key = fields.Char(
        string="OpenAI API Key",
        config_parameter="ai_lead_gen.openai_api_key",
        help="Used for embeddings + chat completion in the RAG assistant. "
             "If left empty, a local TF-IDF fallback retriever is used so "
             "the module still works fully offline.",
    )

    # --- Scraping ---------------------------------------------------------
    ai_lead_gen_scrape_sources = fields.Text(
        string="Scrape Sources (one URL/domain pattern per line)",
        config_parameter="ai_lead_gen.scrape_sources",
        default="",
    )
    ai_lead_gen_rate_limit_per_min = fields.Integer(
        string="Scrape Rate Limit (requests/minute)",
        config_parameter="ai_lead_gen.rate_limit_per_min",
        default=20,
    )
    ai_lead_gen_max_retries = fields.Integer(
        string="Max Retries on Failure",
        config_parameter="ai_lead_gen.max_retries",
        default=3,
    )
    ai_lead_gen_dedupe_threshold = fields.Integer(
        string="Fuzzy Dedupe Match Threshold (0-100)",
        config_parameter="ai_lead_gen.dedupe_threshold",
        default=88,
    )

    # --- Scoring weights --------------------------------------------------
    ai_lead_gen_weight_industry = fields.Integer(
        string="Weight: Industry Match",
        config_parameter="ai_lead_gen.weight_industry",
        default=30,
    )
    ai_lead_gen_weight_size = fields.Integer(
        string="Weight: Company Size Fit",
        config_parameter="ai_lead_gen.weight_size",
        default=25,
    )
    ai_lead_gen_weight_engagement = fields.Integer(
        string="Weight: Engagement Signals",
        config_parameter="ai_lead_gen.weight_engagement",
        default=30,
    )
    ai_lead_gen_weight_recency = fields.Integer(
        string="Weight: Recency",
        config_parameter="ai_lead_gen.weight_recency",
        default=15,
    )

    def set_values(self):
        res = super().set_values()
        crm_lead = self.env["crm.lead"]
        if hasattr(crm_lead, "trigger_full_rescore"):
            crm_lead.sudo().with_context(skip_score_recompute=False).trigger_full_rescore()
        return res
