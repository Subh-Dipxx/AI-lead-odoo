# -*- coding: utf-8 -*-
import json
import logging
from datetime import datetime

from odoo import models

_logger = logging.getLogger(__name__)


class LeadScoringService(models.AbstractModel):
    """Pure scoring logic kept separate from the crm.lead model so it can be
    unit tested without touching ORM records (see tests/test_scoring.py).
    """
    _name = "ai.lead.scoring.service"
    _description = "Weighted Lead Scoring Service"

    def _get_weights(self):
        icp = self.env["ir.config_parameter"].sudo()
        return {
            "industry": int(icp.get_param("ai_lead_gen.weight_industry", 30)),
            "size": int(icp.get_param("ai_lead_gen.weight_size", 25)),
            "engagement": int(icp.get_param("ai_lead_gen.weight_engagement", 30)),
            "recency": int(icp.get_param("ai_lead_gen.weight_recency", 15)),
        }

    def compute_component_scores(self, lead_values, target_industry=None,
                                   target_size_range=None):
        """Compute the 0-100 sub-score for each factor, independent of weights.

        lead_values: dict with keys industry, employee_count/size,
                     engagement_signals (list), scrape_timestamp/last_activity.
        Returns dict of component -> (0-100 score, explanation string).
        """
        components = {}

        # Industry match
        industry = (lead_values.get("industry") or "").lower().strip()
        target = (target_industry or "").lower().strip()
        if not target:
            ind_score, ind_reason = 60, "No target industry set; neutral score"
        elif target and target in industry:
            ind_score, ind_reason = 100, f"Industry '{industry}' matches target '{target}'"
        elif industry:
            ind_score, ind_reason = 30, f"Industry '{industry}' does not match target '{target}'"
        else:
            ind_score, ind_reason = 10, "No industry captured on lead"
        components["industry"] = (ind_score, ind_reason)

        # Company size fit
        size = lead_values.get("employee_count") or lead_values.get("size")
        lo, hi = target_size_range or (10, 500)
        if size is None:
            size_score, size_reason = 20, "No employee count captured"
        elif lo <= size <= hi:
            size_score, size_reason = 100, f"{size} employees within target range {lo}-{hi}"
        else:
            distance = min(abs(size - lo), abs(size - hi))
            size_score = max(0, 100 - distance)
            size_reason = f"{size} employees outside target range {lo}-{hi}"
        components["size"] = (size_score, size_reason)

        # Engagement signals
        signals = lead_values.get("engagement_signals") or []
        weight_per_signal = 25
        eng_score = min(100, len(signals) * weight_per_signal)
        eng_reason = (f"{len(signals)} signal(s) detected: {', '.join(signals)}"
                      if signals else "No engagement signals detected")
        components["engagement"] = (eng_score, eng_reason)

        # Recency: how fresh is the data
        ts = lead_values.get("scrape_timestamp") or lead_values.get("last_activity")
        if not ts:
            rec_score, rec_reason = 40, "No timestamp available"
        else:
            if isinstance(ts, str):
                try:
                    ts = datetime.fromisoformat(ts)
                except ValueError:
                    ts = None
            if ts is None:
                rec_score, rec_reason = 40, "Unparseable timestamp"
            else:
                age_days = max(0, (datetime.now() - ts).days)
                rec_score = max(0, 100 - age_days * 3)
                rec_reason = f"Data is {age_days} day(s) old"
        components["recency"] = (rec_score, rec_reason)

        return components

    def compute_score(self, lead_values, target_industry=None, target_size_range=None):
        """Returns (total_score:int 0-100, breakdown:dict serializable to JSON)."""
        weights = self._get_weights()
        total_weight = sum(weights.values()) or 1
        components = self.compute_component_scores(
            lead_values, target_industry, target_size_range
        )

        breakdown = {}
        weighted_sum = 0.0
        for key, (raw_score, reason) in components.items():
            w = weights.get(key, 0)
            contribution = raw_score * w / total_weight
            weighted_sum += contribution
            breakdown[key] = {
                "raw_score": raw_score,
                "weight": w,
                "contribution": round(contribution, 2),
                "reason": reason,
            }

        total = int(round(weighted_sum))
        return total, breakdown

    def score_band(self, score):
        if score >= 75:
            return "hot"
        if score >= 45:
            return "warm"
        return "cold"

    def next_action(self, score, stage_name=None, last_touch_days=None):
        """AI-suggested next step: call now / wait / drop, with one-line reason."""
        band = self.score_band(score)
        if band == "hot" and (last_touch_days is None or last_touch_days >= 1):
            return "call_now", f"Score {score} is hot and lead hasn't been touched recently — call now."
        if band == "hot":
            return "wait", f"Score {score} is hot but already contacted today — wait for reply."
        if band == "warm":
            return "wait", f"Score {score} is warm — nurture via sequence, revisit in a few days."
        return "drop", f"Score {score} is cold — low fit, deprioritize or drop."
