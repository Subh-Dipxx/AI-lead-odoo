# -*- coding: utf-8 -*-
import json
import re

from odoo import api, fields, models

PAGE_SIZE = 5

# Very small intent grammar for "tool actions from chat". A production build
# would route this through an LLM function-calling schema; this keeps the
# sample self-contained and testable without a live API key.
TOOL_PATTERNS = [
    (re.compile(r"\bscore (these|them|the results)\b", re.I), "score_leads"),
    (re.compile(r"\bassign top (\d+)\b", re.I), "assign_top_n"),
    (re.compile(r"\bstart (a |the )?follow[- ]?up sequence\b", re.I), "start_sequence"),
]


class AiChatConversation(models.Model):
    """A single chat thread with a salesperson. Holds the active lead-search
    domain + pagination cursor so follow-up questions ("now only fintech")
    and "show more" pages keep context without re-querying from scratch.
    """
    _name = "ai.chat.conversation"
    _description = "AI Assistant Conversation"
    _order = "write_date desc"

    name = fields.Char(default="New Conversation")
    user_id = fields.Many2one("res.users", default=lambda self: self.env.user)
    message_ids = fields.One2many("ai.chat.message", "conversation_id", string="Messages")
    active_domain_json = fields.Text(default="[]", help="Current lead search scope, refined by follow-ups.")
    last_result_ids_json = fields.Text(default="[]")
    page_index = fields.Integer(default=0)
    pending_action_json = fields.Text(help="Tool action awaiting user confirmation.")

    # ------------------------------------------------------------------
    def _history_for_llm(self):
        return [{"role": m.role, "content": m.content} for m in self.message_ids]

    def _post(self, role, content, meta=None):
        return self.env["ai.chat.message"].create({
            "conversation_id": self.id,
            "role": role,
            "content": content,
            "meta_json": json.dumps(meta or {}),
        })

    def _detect_tool_intent(self, text):
        for pattern, action in TOOL_PATTERNS:
            m = pattern.search(text)
            if m:
                payload = {}
                if action == "assign_top_n":
                    payload["n"] = int(m.group(1))
                return action, payload
        return None, {}

    def _refine_domain(self, text, rag_service):
        """Handle a supported fresh query or refine the current lead scope.

        A structured query is parsed by the RAG service so direct service calls
        and chat use the same domain rules.
        """
        domain = json.loads(self.active_domain_json or "[]")
        m = re.search(r"only (the )?([a-z0-9 ]+?)\s*(ones|leads)?$", text.strip(), re.I)
        if m and domain:
            keyword = m.group(2).strip()
            domain = domain + [("ai_industry", "ilike", keyword)]
            return domain, True
        parsed_domain, is_structured = rag_service._parse_lead_query(text)
        if is_structured:
            return parsed_domain, True
        return domain, False

    def ask(self, text):
        """Main entry point used by the controller. Returns a dict with the
        assistant's text answer, the current page of lead results, paging
        info, and any pending tool action needing confirmation.
        """
        self.ensure_one()
        self._post("user", text)

        action, payload = self._detect_tool_intent(text)
        if action:
            self.pending_action_json = json.dumps({"action": action, "payload": payload})
            confirm_text = {
                "score_leads": "I'll recompute AI fit scores for the current result set. Confirm?",
                "assign_top_n": f"I'll assign the top {payload.get('n')} leads in the current results to you. Confirm?",
                "start_sequence": "I'll start the day 0/3/7 follow-up sequence on the current result set. Confirm?",
            }[action]
            self._post("assistant", confirm_text, meta={"needs_confirmation": True, "action": action})
            return {"text": confirm_text, "needs_confirmation": True, "action": action,
                    "results": self._current_page_leads_summary()}

        rag_service = self.env["ai.rag.service"]
        domain, was_refinement = self._refine_domain(text, rag_service)
        if not was_refinement:
            domain = []  # fresh query: let retrieval semantics decide scope, unfiltered by prior domain

        retrieved = rag_service.retrieve_with_discovery(text, domain=domain, top_k=200)
        self.active_domain_json = json.dumps(domain)
        self.last_result_ids_json = json.dumps(retrieved.ids)
        self.page_index = 0

        answer = rag_service.answer(text, domain=domain, history=self._history_for_llm())
        self._post("assistant", answer["text"], meta={"cited_lead_ids": answer["cited_lead_ids"]})

        return {
            "text": answer["text"],
            "needs_confirmation": False,
            "results": self._current_page_leads_summary(),
            "has_more": len(retrieved) > PAGE_SIZE,
        }

    def show_more(self):
        self.ensure_one()
        self.page_index += 1
        return {"results": self._current_page_leads_summary()}

    def _current_page_leads_summary(self):
        ids = json.loads(self.last_result_ids_json or "[]")
        start = self.page_index * PAGE_SIZE
        page_ids = ids[start:start + PAGE_SIZE]
        leads = self.env["crm.lead"].sudo().browse(page_ids)
        return [{
            "id": l.id, "name": l.partner_name or l.name, "score": l.ai_score,
            "band": l.ai_score_band, "industry": l.ai_industry,
        } for l in leads]

    def confirm_pending_action(self):
        self.ensure_one()
        if not self.pending_action_json:
            return {"text": "Nothing to confirm."}
        payload = json.loads(self.pending_action_json)
        action, params = payload["action"], payload.get("payload", {})
        ids = json.loads(self.last_result_ids_json or "[]")
        leads = self.env["crm.lead"].sudo().browse(ids)

        if action == "score_leads":
            leads.action_recompute_score()
            text = f"Recomputed AI scores for {len(leads)} lead(s)."
        elif action == "assign_top_n":
            n = params.get("n", 5)
            top = leads.sorted(key=lambda l: l.ai_score, reverse=True)[:n]
            top.write({"user_id": self.env.user.id})
            text = f"Assigned {len(top)} lead(s) to you."
        elif action == "start_sequence":
            self.env["ai.sequence.step.instance"]._start_sequence_for_leads(leads)
            text = f"Started the follow-up sequence on {len(leads)} lead(s)."
        else:
            text = "Unknown action."

        self.pending_action_json = False
        self._post("assistant", text)
        return {"text": text, "results": self._current_page_leads_summary()}

    def cancel_pending_action(self):
        self.pending_action_json = False
        self._post("assistant", "Cancelled.")
        return {"text": "Cancelled."}


class AiChatMessage(models.Model):
    _name = "ai.chat.message"
    _description = "AI Assistant Chat Message"
    _order = "create_date asc"

    conversation_id = fields.Many2one("ai.chat.conversation", required=True, ondelete="cascade")
    role = fields.Selection([("user", "User"), ("assistant", "Assistant")], required=True)
    content = fields.Text(required=True)
    meta_json = fields.Text()
