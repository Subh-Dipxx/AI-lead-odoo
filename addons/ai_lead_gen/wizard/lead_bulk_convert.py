# -*- coding: utf-8 -*-
from odoo import fields, models


class AiLeadBulkConvertWizard(models.TransientModel):
    _name = "ai.lead.bulk.convert.wizard"
    _description = "Bulk Convert Leads to Customers + Sale Orders"

    lead_ids = fields.Many2many("crm.lead", string="Leads to Convert")
    summary_html = fields.Html(readonly=True)

    def action_confirm(self):
        self.ensure_one()
        result = self.lead_ids.action_bulk_convert()
        lines = ["<ul>"]
        for ok in result["succeeded"]:
            lines.append(f"<li>&#9989; {ok['lead']} &rarr; Sale Order {ok['order']}</li>")
        for fail in result["failed"]:
            lines.append(f"<li>&#10060; {fail['lead']}: {fail['error']}</li>")
        lines.append("</ul>")
        self.summary_html = "".join(lines)
        return {
            "type": "ir.actions.act_window",
            "res_model": "ai.lead.bulk.convert.wizard",
            "res_id": self.id,
            "view_mode": "form",
            "target": "new",
        }
