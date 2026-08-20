# -*- coding: utf-8 -*-
import json
import logging
from odoo import api, fields, models
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)


class AiScrapeCandidate(models.Model):
    _name = "ai.scrape.candidate"
    _description = "AI Scrape Job Candidate Company"
    _order = "ai_score desc, id desc"

    job_id = fields.Many2one("ai.scrape.job", string="Scrape Job", required=True, ondelete="cascade")
    name = fields.Char(string="Company Name", required=True)
    website = fields.Char(string="Website")
    domain = fields.Char(string="Domain")
    location = fields.Char(string="Location")
    industry = fields.Char(string="Industry")
    description = fields.Text(string="Description")
    employee_count = fields.Integer(string="Employees")
    email = fields.Char(string="Email")
    phone = fields.Char(string="Phone")
    source_url = fields.Char(string="Source URL")
    hiring_evidence = fields.Text(string="Hiring Evidence")
    location_evidence = fields.Text(string="Location Evidence")
    ai_confidence_score = fields.Float(string="Confidence Score")
    rejection_reason = fields.Char(string="Rejection Reason")

    ai_score = fields.Float(string="AI Fit Score", default=0.0)
    ai_score_band = fields.Selection(
        [
            ("excellent", "Excellent (90-100)"),
            ("good", "Good (75-89)"),
            ("moderate", "Moderate (60-74)"),
            ("low", "Low (<60)"),
        ],
        string="Score Band",
        compute="_compute_score_band",
        store=True,
    )
    ai_score_breakdown_json = fields.Text(string="Score Breakdown JSON")

    state = fields.Selection(
        [
            ("candidate", "Candidate"),
            ("imported", "Imported"),
            ("duplicate", "Duplicate"),
            ("rejected", "Rejected"),
        ],
        default="candidate",
        string="Status",
        required=True,
    )
    lead_id = fields.Many2one("crm.lead", string="Imported CRM Lead", readonly=True)
    selected = fields.Boolean(string="Select", default=True)

    @api.depends("ai_score")
    def _compute_score_band(self):
        for rec in self:
            score = rec.ai_score or 0.0
            if score >= 90:
                rec.ai_score_band = "excellent"
            elif score >= 75:
                rec.ai_score_band = "good"
            elif score >= 60:
                rec.ai_score_band = "moderate"
            else:
                rec.ai_score_band = "low"

    def action_import_to_crm(self):
        """Imports candidate records into crm.lead after checking deduplication."""
        dedupe_service = self.env["ai.lead.dedupe.service"]
        imported_leads = self.env["crm.lead"]

        for cand in self:
            if cand.state == "imported" and cand.lead_id:
                continue

            raw_lead_dict = {
                "name": cand.name,
                "website": cand.website,
                "domain": cand.domain,
                "email": cand.email,
                "phone": cand.phone,
            }

            dup_info = dedupe_service.find_duplicate(raw_lead_dict)
            if dup_info:
                cand.write({"state": "duplicate"})
                cand.job_id._log(f"Candidate '{cand.name}' matched existing duplicate CRM Lead #{dup_info.id}.")
                continue

            confidence_score = cand.ai_confidence_score or 0.0
            if confidence_score >= 80:
                crm_confidence_score = "high"
            elif confidence_score >= 60:
                crm_confidence_score = "medium"
            else:
                crm_confidence_score = "low"

            lead_vals = {
                "name": cand.name,
                "partner_name": cand.name,
                "website": cand.website,
                "email_from": cand.email,
                "phone": cand.phone,
                "description": cand.description or f"Imported from scrape job: {cand.job_id.name}",
                "type": "opportunity",
                "ai_scrape_job_id": cand.job_id.id,
                "ai_source_url": cand.source_url or cand.website,
                "ai_confidence_score": crm_confidence_score,
                "ai_scrape_timestamp": fields.Datetime.now(),
                "ai_industry": cand.industry,
                "ai_employee_count": cand.employee_count,
                "ai_location_evidence": cand.location_evidence or cand.location,
                "ai_hiring_evidence": cand.hiring_evidence,
                "ai_score": cand.ai_score,
                "ai_score_breakdown_json": cand.ai_score_breakdown_json,
            }

            lead = self.env["crm.lead"].sudo().create(lead_vals)
            try:
                lead.action_recompute_score()
            except Exception:
                pass

            cand.write({
                "state": "imported",
                "lead_id": lead.id,
            })
            cand.job_id._safe_write({"leads_imported": cand.job_id.leads_imported + 1})
            cand.job_id._log(f"IMPORTED LEAD: '{cand.name}' created as CRM Lead #{lead.id}.")
            imported_leads |= lead

        return imported_leads
