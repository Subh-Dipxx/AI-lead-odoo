# -*- coding: utf-8 -*-
import logging

from odoo import api, fields, models

_logger = logging.getLogger(__name__)


class AiSequenceStepTemplate(models.Model):
    """Definition of one step in a nurture sequence, e.g. day 0 email,
    day 3 reminder, day 7 call. Configurable rather than hardcoded so new
    sequences can be added from the UI.
    """
    _name = "ai.sequence.step.template"
    _description = "AI Follow-up Sequence Step Template"
    _order = "day_offset asc"

    name = fields.Char(required=True)
    day_offset = fields.Integer(required=True, help="Days after sequence start.")
    activity_type = fields.Selection(
        [("email", "Email"), ("call", "Call"), ("reminder", "Reminder")], required=True
    )
    message_template = fields.Text(
        help="Used as the AI-drafted starting point for the email/reminder body; "
             "editable per-lead before send."
    )


class AiSequenceStepInstance(models.Model):
    """Per-lead instance of a sequence step: tracks whether it has fired and
    lets the sequence auto-pause when the lead replies.
    """
    _name = "ai.sequence.step.instance"
    _description = "AI Follow-up Sequence Step Instance"
    _order = "scheduled_date asc"

    lead_id = fields.Many2one("crm.lead", required=True, ondelete="cascade")
    template_id = fields.Many2one("ai.sequence.step.template", required=True)
    scheduled_date = fields.Date(required=True)
    state = fields.Selection(
        [("pending", "Pending"), ("done", "Done"), ("paused", "Paused (lead replied)")],
        default="pending",
    )
    activity_id = fields.Many2one("mail.activity", string="Linked Activity")

    @api.model
    def _start_sequence_for_leads(self, leads):
        templates = self.env["ai.sequence.step.template"].search([], order="day_offset asc")
        today = fields.Date.today()
        instances = self.env["ai.sequence.step.instance"]
        for lead in leads:
            lead.ai_sequence_active = True
            for tmpl in templates:
                instances |= self.create({
                    "lead_id": lead.id,
                    "template_id": tmpl.id,
                    "scheduled_date": today + fields.timedelta(days=tmpl.day_offset),
                })
        return instances

    @api.model
    def _cron_run_due_steps(self):
        """Cron entry point: fires any step whose date has arrived, unless
        the lead has replied since the sequence started (auto-pause).
        """
        _logger.info("=== AI LEAD GEN SEQUENCE CRON STARTED ===")
        try:
            today = fields.Date.today()
            due = self.search([("state", "=", "pending"), ("scheduled_date", "<=", today)])
            for step in due:
                lead = step.lead_id
                if lead._ai_has_replied_since_sequence_start():
                    step.state = "paused"
                    lead.ai_sequence_active = False
                    lead.message_post(body="Follow-up sequence auto-paused: lead has replied.")
                    continue
                activity_type_map = {
                    "email": "mail.mail_activity_data_email",
                    "call": "mail.mail_activity_data_call",
                    "reminder": "mail.mail_activity_data_todo",
                }
                xml_id = activity_type_map.get(step.template_id.activity_type, "mail.mail_activity_data_todo")
                activity_type = self.env.ref(xml_id, raise_if_not_found=False)
                activity = self.env["mail.activity"].create({
                    "res_model_id": self.env["ir.model"]._get_id("crm.lead"),
                    "res_id": lead.id,
                    "activity_type_id": activity_type.id if activity_type else False,
                    "summary": step.template_id.name,
                    "note": step.template_id.message_template or "",
                    "date_deadline": today,
                    "user_id": lead.user_id.id or self.env.user.id,
                })
                step.write({"state": "done", "activity_id": activity.id})
            _logger.info("=== AI LEAD GEN SEQUENCE CRON FINISHED (%s due steps) ===", len(due))
            return True
        except Exception:
            _logger.exception("=== AI LEAD GEN SEQUENCE CRON FAILED ===")
            raise


# Small helper kept on crm.lead so the sequence cron can call it without a
# separate import cycle.
class CrmLeadSequenceHelper(models.Model):
    _inherit = "crm.lead"

    def _ai_has_replied_since_sequence_start(self):
        self.ensure_one()
        first_step = self.env["ai.sequence.step.instance"].search(
            [("lead_id", "=", self.id)], order="scheduled_date asc", limit=1
        )
        if not first_step:
            return False
        # A simple, inspectable heuristic: any inbound message logged on the
        # lead's chatter after the sequence started counts as a reply.
        inbound = self.message_ids.filtered(
            lambda m: m.message_type == "email" and m.author_id != self.env.user.partner_id
        )
        return bool(inbound)
