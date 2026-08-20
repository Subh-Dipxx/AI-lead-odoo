# -*- coding: utf-8 -*-
import re

from odoo import models

try:
    from rapidfuzz import fuzz
except ImportError:  # pragma: no cover
    fuzz = None


def _normalize(text):
    if not text:
        return ""
    text = text.lower().strip()
    text = re.sub(r"https?://(www\.)?", "", text)
    text = re.sub(r"[^a-z0-9]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


class AiLeadDedupeService(models.AbstractModel):
    """Fuzzy-matches scraped candidates against existing crm.lead /
    res.partner records.
    """
    _name = "ai.lead.dedupe.service"
    _description = "AI Lead Fuzzy Dedupe Service"

    def build_key(self, raw_lead):
        """Normalized key used as a first-pass index lookup."""
        domain = _normalize(raw_lead.get("website") or "")
        name = _normalize(raw_lead.get("name") or "")
        return domain or name

    def _threshold(self):
        icp = self.env["ir.config_parameter"].sudo()
        return int(icp.get_param("ai_lead_gen.dedupe_threshold", 88))

    def _similarity(self, a, b):
        a, b = _normalize(a), _normalize(b)
        if not a or not b:
            return 0
        if fuzz is not None:
            return fuzz.token_sort_ratio(a, b)
        set_a, set_b = set(a.split()), set(b.split())
        if not set_a or not set_b:
            return 0
        return int(100 * len(set_a & set_b) / len(set_a | set_b))

    def find_duplicate(self, raw_lead):
        """Return the matching crm.lead record, or an empty recordset."""
        Lead = self.env["crm.lead"].sudo()
        candidate_name = raw_lead.get("name") or ""
        candidate_site = raw_lead.get("website") or ""
        threshold = self._threshold()

        key = self.build_key(raw_lead)
        candidates = Lead
        if key:
            candidates |= Lead.search([("ai_dedupe_key", "=", key)], limit=5)
        if candidate_name:
            candidates |= Lead.search(
                [("partner_name", "ilike", candidate_name[:4])], limit=25
            )

        best_match, best_score = None, 0
        for lead in candidates:
            name_score = self._similarity(candidate_name, lead.partner_name or lead.name)
            site_score = self._similarity(candidate_site, lead.website or "")
            score = max(name_score, site_score)
            if score > best_score:
                best_match, best_score = lead, score

        if best_match and best_score >= threshold:
            return best_match
        return Lead

    def find_all_duplicate_clusters(self, domain=None):
        """Group likely duplicate leads together for user review."""
        Lead = self.env["crm.lead"].sudo()
        domain = domain or [("active", "=", True)]
        leads = Lead.search(domain, order="id asc")
        threshold = self._threshold()

        clusters = []
        seen_ids = set()
        leads_list = list(leads)
        for i, lead in enumerate(leads_list):
            if lead.id in seen_ids:
                continue
            group = [lead]
            for other in leads_list[i + 1:]:
                if other.id in seen_ids:
                    continue
                score = max(
                    self._similarity(lead.partner_name or lead.name,
                                      other.partner_name or other.name),
                    self._similarity(lead.website or "", other.website or ""),
                )
                if score >= threshold:
                    group.append(other)
                    seen_ids.add(other.id)
            if len(group) > 1:
                seen_ids.add(lead.id)
                clusters.append(group)
        return clusters

    def merge_group(self, leads):
        """Merge a group of duplicate leads."""
        leads = leads.sorted(key=lambda l: len(l.name or ""), reverse=True)
        survivor = leads[0]
        mergeable_fields = [
            "email_from", "phone", "website", "partner_name", "street", "city",
            "ai_industry", "ai_employee_count", "ai_engagement_signals",
        ]
        for other in leads[1:]:
            values = {}
            for field_name in mergeable_fields:
                current = getattr(survivor, field_name)
                candidate = getattr(other, field_name)
                if not current and candidate:
                    values[field_name] = candidate
            if values:
                survivor.write(values)
            other.write({"active": False})
            survivor.message_post(
                body=f"Merged duplicate lead '{other.name}' (#{other.id}) into this record."
            )
        return survivor
