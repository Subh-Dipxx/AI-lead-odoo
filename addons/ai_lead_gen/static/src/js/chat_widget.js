/** @odoo-module **/

import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { Component, useState, onWillStart } from "@odoo/owl";

class AiLeadChatWidget extends Component {
    static template = "ai_lead_gen.ChatWidget";

    setup() {
        this.orm = useService("orm");
        this.rpc = useService("rpc");
        this.state = useState({
            conversationId: null,
            messages: [],
            results: [],
            hasMore: false,
            pendingAction: null,
            input: "",
            streaming: false,
        });
        onWillStart(async () => {
            await this._ensureConversation();
        });
    }

    async _ensureConversation() {
        if (Number.isInteger(this.state.conversationId) && this.state.conversationId > 0) {
            return true;
        }

        try {
            const result = await this.rpc("/ai_lead_gen/chat/new");
            const conversationId = result?.conversation_id;
            if (!Number.isInteger(conversationId) || conversationId <= 0) {
                throw new Error("Conversation endpoint returned no valid ID");
            }
            this.state.conversationId = conversationId;
            return true;
        } catch (error) {
            console.error("Failed to create AI chat conversation:", error);
            return false;
        }
    }

    async onSend() {
        const text = this.state.input.trim();
        if (!text || this.state.streaming) return;
        this.state.streaming = true;
        if (!(await this._ensureConversation())) {
            this.state.streaming = false;
            this.state.messages.push({
                role: "assistant",
                content: "Unable to start a chat conversation. Please try again.",
            });
            return;
        }
        this.state.messages.push({ role: "user", content: text });
        this.state.input = "";

        const assistantMsg = { role: "assistant", content: "" };
        this.state.messages.push(assistantMsg);

        const url = `/ai_lead_gen/chat/stream?conversation_id=${this.state.conversationId}&text=${encodeURIComponent(text)}`;
        const resp = await fetch(url, { headers: { Accept: "text/event-stream" } });
        const reader = resp.body.getReader();
        const decoder = new TextDecoder();
        let buffer = "";

        while (true) {
            const { value, done } = await reader.read();
            if (done) break;
            buffer += decoder.decode(value, { stream: true });
            const events = buffer.split("\n\n");
            buffer = events.pop();
            for (const evt of events) {
                if (!evt.startsWith("data: ")) continue;
                const payload = JSON.parse(evt.slice(6));
                if (payload.chunk) {
                    assistantMsg.content += payload.chunk;
                }
                if (payload.done) {
                    this.state.results = payload.results || [];
                    this.state.hasMore = !!payload.has_more;
                    if (payload.needs_confirmation) {
                        this.state.pendingAction = payload.action;
                    }
                }
            }
        }
        this.state.streaming = false;
    }

    async onShowMore() {
        const res = await this.orm.call("ai.chat.conversation", "show_more", [[this.state.conversationId]]);
        this.state.results = [...this.state.results, ...(res.results || [])];
    }

    async onConfirm() {
        const res = await this.orm.call("ai.chat.conversation", "confirm_pending_action", [[this.state.conversationId]]);
        this.state.messages.push({ role: "assistant", content: res.text });
        this.state.pendingAction = null;
    }

    async onCancelAction() {
        const res = await this.orm.call("ai.chat.conversation", "cancel_pending_action", [[this.state.conversationId]]);
        this.state.messages.push({ role: "assistant", content: res.text });
        this.state.pendingAction = null;
    }

    onInputKeydown(ev) {
        if (ev.key === "Enter" && !ev.shiftKey) {
            ev.preventDefault();
            this.onSend();
        }
    }
}

registry.category("actions").add("ai_lead_gen.chat_widget", AiLeadChatWidget);
