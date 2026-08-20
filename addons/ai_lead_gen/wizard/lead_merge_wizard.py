# -*- coding: utf-8 -*-
from odoo import fields, models


class AiLeadMergeWizard(models.TransientModel):
    _name = "ai.lead.merge.wizard"
    _description = "AI Duplicate-Merge Assistant"

    proposal_html = fields.Html(readonly=True)
    cluster_ids_json = fields.Text()

    def action_scan(self):
        self.ensure_one()
        clusters = self.env["ai.lead.dedupe.service"].find_all_duplicate_clusters()
        lines = ["<p>Proposed merges (richest fields kept automatically):</p><ul>"]
        cluster_data = []
        for group in clusters:
            ids = [l.id for l in group]
            cluster_data.append(ids)
            names = ", ".join(l.name for l in group)
            lines.append(f"<li>{names} (ids: {ids})</li>")
        lines.append("</ul>")
        if not clusters:
            lines = ["<p>No likely duplicates found.</p>"]
        self.proposal_html = "".join(lines)
        import json
        self.cluster_ids_json = json.dumps(cluster_data)
        return {
            "type": "ir.actions.act_window",
            "res_model": "ai.lead.merge.wizard",
            "res_id": self.id,
            "view_mode": "form",
            "target": "new",
        }

    def action_merge_all(self):
        import json
        self.ensure_one()
        clusters = json.loads(self.cluster_ids_json or "[]")
        service = self.env["ai.lead.dedupe.service"]
        for ids in clusters:
            leads = self.env["crm.lead"].browse(ids)
            service.merge_group(leads)
        return {"type": "ir.actions.act_window_close"}
