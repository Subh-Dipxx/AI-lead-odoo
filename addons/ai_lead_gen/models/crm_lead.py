# -*- coding: utf-8 -*-
import json
import logging

from odoo import api, fields, models

_logger = logging.getLogger(__name__)


class CrmLead(models.Model):
    _inherit = "crm.lead"

    # --- AI scraping metadata ------------------------------------------
    ai_source_url = fields.Char(string="Source URL", copy=False)
    ai_scrape_timestamp = fields.Datetime(string="Scraped At", copy=False)
    ai_scrape_job_id = fields.Many2one("ai.scrape.job", string="Scrape Job", copy=False)
    ai_engagement_signals = fields.Char(
        string="Engagement Signals (comma-separated)",
        help="e.g. visited_pricing,downloaded_whitepaper,job_post_developer",
    )
    ai_employee_count = fields.Integer(string="Employee Count (scraped)")
    ai_industry = fields.Char(string="Industry (scraped)")
    ai_dedupe_key = fields.Char(
        string="Dedupe Key", index=True, copy=False,
        help="Normalized company-name+domain key used for fuzzy dedupe.",
    )
    ai_confidence_score = fields.Selection(
        [("high", "High"), ("medium", "Medium"), ("low", "Low")],
        string="Extraction Confidence", default="high", copy=False,
    )
    ai_page_type = fields.Char(string="Scraped Page Type", copy=False)
    ai_location_evidence = fields.Text(string="Location Evidence", copy=False)
    ai_hiring_evidence = fields.Text(string="Hiring Evidence", copy=False)
    ai_social_links_json = fields.Text(string="Social Links (JSON)", copy=False)

    # --- Scoring ----------------------------------------------------------
    ai_score = fields.Integer(string="AI Fit Score", default=0, copy=False)
    ai_score_band = fields.Selection(
        [("hot", "Hot"), ("warm", "Warm"), ("cold", "Cold")],
        string="Score Band", default="cold", copy=False,
    )
    ai_score_breakdown_json = fields.Text(string="Score Breakdown (JSON)", copy=False)

    # --- AI-suggested next action ------------------------------------------
    ai_next_action = fields.Selection(
        [("call_now", "Call Now"), ("wait", "Wait / Nurture"), ("drop", "Drop")],
        string="AI Next Action", copy=False,
    )
    ai_next_action_reason = fields.Char(string="Next Action Reason", copy=False)

    # --- sequence automation ------------------------------------------
    ai_sequence_active = fields.Boolean(string="In Follow-up Sequence", default=False)
    ai_sequence_step_ids = fields.One2many(
        "ai.sequence.step.instance", "lead_id", string="Sequence Steps"
    )

    # ------------------------------------------------------------------
    # Scoring
    # ------------------------------------------------------------------
    def _lead_values_for_scoring(self):
        self.ensure_one()
        signals = [s.strip() for s in (self.ai_engagement_signals or "").split(",") if s.strip()]
        return {
            "industry": self.ai_industry or "",
            "employee_count": self.ai_employee_count or None,
            "engagement_signals": signals,
            "scrape_timestamp": self.ai_scrape_timestamp,
        }

    def action_recompute_score(self):
        """Recompute the AI fit score + explainable breakdown for these leads."""
        service = self.env["ai.lead.scoring.service"]
        for lead in self:
            values = lead._lead_values_for_scoring()
            score, breakdown = service.compute_score(values)
            band = service.score_band(score)
            last_touch_days = None
            if lead.activity_date_deadline:
                last_touch_days = (fields.Date.today() - lead.activity_date_deadline).days
            action, reason = service.next_action(score, lead.stage_id.name, last_touch_days)
            lead.write({
                "ai_score": score,
                "ai_score_band": band,
                "ai_score_breakdown_json": json.dumps(breakdown),
                "ai_next_action": action,
                "ai_next_action_reason": reason,
            })
            lead._apply_score_band_stage()
        return True

    def _apply_score_band_stage(self):
        """Auto-assign priority based on score band. Stage auto-progression is
        intentionally limited to *priority* (star rating) rather than forcibly
        moving pipeline stage, so salespeople keep control of the pipeline
        while still seeing AI urgency at a glance.
        """
        self.ensure_one()
        priority_map = {"hot": "3", "warm": "1", "cold": "0"}
        priority = priority_map.get(self.ai_score_band, "0")
        if self.priority != priority:
            self.priority = priority

    @api.model
    def trigger_full_rescore(self):
        """Called when scoring weights change in settings. Queues an async
        recompute over all leads instead of blocking the settings save.
        """
        cron = self.env.ref("ai_lead_gen.ir_cron_rescore_all_leads", raise_if_not_found=False)
        if cron:
            cron.sudo()._trigger()
        else:
            # fallback: do it synchronously in dev if cron record is missing
            self.search([]).action_recompute_score()

    def action_rescore_batch_cron(self, batch_size=200):
        """Cron entry point: rescan in manageable batches to avoid long locks."""
        _logger.info("=== AI LEAD GEN RESCORE CRON STARTED ===")
        try:
            leads = self.search([], limit=batch_size, order="write_date asc")
            if leads:
                leads.action_recompute_score()
            _logger.info("=== AI LEAD GEN RESCORE CRON FINISHED (%s leads) ===", len(leads))
            return True
        except Exception:
            _logger.exception("=== AI LEAD GEN RESCORE CRON FAILED ===")
            raise

    # ------------------------------------------------------------------
    # Conversion to customer + sale order
    # ------------------------------------------------------------------
    def action_convert_to_customer(self):
        """Convert a qualified lead into a res.partner + draft sale.order for
        the seeded demo product. Returns the created sale.order recordset.
        """
        SaleOrder = self.env["sale.order"]
        demo_product = self.env.ref("ai_lead_gen.product_demo_dummy", raise_if_not_found=False)
        orders = SaleOrder
        for lead in self:
            partner = lead.partner_id
            if not partner:
                partner = self.env["res.partner"].create({
                    "name": lead.partner_name or lead.contact_name or lead.name,
                    "email": lead.email_from,
                    "phone": lead.phone,
                    "street": lead.street,
                    "city": lead.city,
                    "is_company": bool(lead.partner_name),
                })
                lead.partner_id = partner.id
            order_lines = []
            if demo_product:
                order_lines.append((0, 0, {
                    "product_id": demo_product.id,
                    "product_uom_qty": 1,
                }))
            order = SaleOrder.create({
                "partner_id": partner.id,
                "opportunity_id": lead.id,
                "order_line": order_lines,
            })
            lead.message_post(body=f"Converted to customer, draft Sale Order {order.name} created.")
            if lead.stage_id and not lead.stage_id.is_won:
                won_stage = self.env["crm.stage"].search([("is_won", "=", True)], limit=1)
                if won_stage:
                    lead.stage_id = won_stage.id
            orders |= order
        return orders

    def action_bulk_convert(self):
        """Bulk-convert selected leads; returns a summary dict of
        succeeded/failed so the wizard can show results.
        """
        succeeded, failed = [], []
        for lead in self:
            try:
                order = lead.action_convert_to_customer()
                succeeded.append({"lead": lead.name, "order": order.name})
            except Exception as exc:  # noqa: BLE001 - surfaced to the user in wizard
                _logger.exception("Bulk convert failed for lead %s", lead.id)
                failed.append({"lead": lead.name, "error": str(exc)})
        return {"succeeded": succeeded, "failed": failed}
