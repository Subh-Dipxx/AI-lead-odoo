# -*- coding: utf-8 -*-
import json

from odoo import http
from odoo.http import request, Response


class AiLeadGenController(http.Controller):

    @http.route("/ai_lead_gen/chat/new", type="json", auth="user")
    def chat_new(self):
        conv = request.env["ai.chat.conversation"].create({
            "name": "New Conversation"
        })
        return {"conversation_id": conv.id}

    @http.route(
        "/ai_lead_gen/chat/stream",
        type="http",
        auth="user",
        csrf=False
    )
    def chat_stream(self, conversation_id, text, **kwargs):
        conv = request.env["ai.chat.conversation"].browse(
            int(conversation_id)
        )

        if not conv.exists():
            return Response(
                "conversation not found",
                status=404
            )

        rag_service = request.env["ai.rag.service"]

        action, payload = conv._detect_tool_intent(text)

        if action:
            result = conv.ask(text)

            events = [
                {
                    "chunk": result["text"],
                    "done": False,
                },
                {
                    "done": True,
                    "needs_confirmation": True,
                    "action": action,
                    "results": result["results"],
                },
            ]

        else:
            conv._post("user", text)

            domain, was_refinement = conv._refine_domain(
                text,
                rag_service
            )

            if not was_refinement:
                domain = []

            retrieved = rag_service.retrieve_with_discovery(
                text,
                domain=domain,
                top_k=200,
            )

            conv.active_domain_json = json.dumps(domain)
            conv.last_result_ids_json = json.dumps(retrieved.ids)
            conv.page_index = 0

            result = rag_service.answer(
                text,
                domain=domain,
                history=conv._history_for_llm(),
            )

            full_text = result["text"]

            conv._post("assistant", full_text)

            events = [
                {
                    "chunk": full_text,
                    "done": False,
                },
                {
                    "done": True,
                    "results": conv._current_page_leads_summary(),
                    "has_more": len(retrieved) > 5,
                },
            ]

        body = "".join(
            f"data: {json.dumps(event)}\n\n"
            for event in events
        )

        return Response(
            body,
            status=200,
            headers={
                "Content-Type": "text/event-stream",
                "Cache-Control": "no-cache",
            },
        )

    @http.route(
        "/ai_lead_gen/chat/show_more",
        type="json",
        auth="user"
    )
    def chat_show_more(self, conversation_id):
        conv = request.env["ai.chat.conversation"].browse(
            int(conversation_id)
        )
        return conv.show_more()

    @http.route(
        "/ai_lead_gen/chat/confirm",
        type="json",
        auth="user"
    )
    def chat_confirm(self, conversation_id):
        conv = request.env["ai.chat.conversation"].browse(
            int(conversation_id)
        )
        return conv.confirm_pending_action()

    @http.route(
        "/ai_lead_gen/chat/cancel_action",
        type="json",
        auth="user"
    )
    def chat_cancel(self, conversation_id):
        conv = request.env["ai.chat.conversation"].browse(
            int(conversation_id)
        )
        return conv.cancel_pending_action()
