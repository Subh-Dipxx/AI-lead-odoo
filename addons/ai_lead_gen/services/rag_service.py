# -*- coding: utf-8 -*-
import json
import logging
import math
import os
import re
from collections import Counter

from odoo import models

_logger = logging.getLogger(__name__)

try:
    import requests
except ImportError:  # pragma: no cover
    requests = None


def _tokenize(text):
    return re.findall(r"[a-z0-9]+", (text or "").lower())


class AiRagService(models.AbstractModel):
    """RAG pipeline over the scraped-lead corpus.

    Two retrieval backends:
      * OpenAI embeddings (`text-embedding-3-small`) + chat completion, used
        when an API key is configured.
      * A local TF-IDF cosine-similarity retriever with templated grounded
        answers, used otherwise so the whole assignment runs fully offline.
    """

    _name = "ai.rag.service"
    _description = "RAG Assistant Service"

    SIZE_DOMAINS = {
        "small": [("ai_employee_count", "<", 50)],
        "medium": [
            ("ai_employee_count", ">=", 50),
            ("ai_employee_count", "<", 250),
        ],
        "large": [("ai_employee_count", ">=", 250)],
    }

    # The scraper currently normalizes these terms to this exact industry value.
    INDUSTRY_TERMS = ("saas", "software", "technology")
    SCRAPED_LEADS_DOMAIN = ("ai_scrape_job_id", "!=", False)

    # ------------------------------------------------------------------
    # Corpus building
    # ------------------------------------------------------------------

    def _lead_document(self, lead):
        parts = [
            lead.partner_name or "",
            lead.name or "",
            lead.ai_industry or "",
            f"{lead.ai_employee_count or 0} employees",
            lead.ai_engagement_signals or "",
            lead.stage_id.name or "",
            f"score {lead.ai_score}",
        ]
        return " | ".join(p for p in parts if p)

    def _get_api_key(self):
        icp = self.env["ir.config_parameter"].sudo()
        return icp.get_param("ai_lead_gen.openai_api_key") or os.environ.get("OPENAI_API_KEY")

    # ------------------------------------------------------------------
    # Retrieval
    # ------------------------------------------------------------------
    def _local_tfidf_retrieve(self, query, leads, top_k=10):
        """Dependency-free TF-IDF + cosine similarity retriever."""
        docs = {lead.id: _tokenize(self._lead_document(lead)) for lead in leads}
        query_tokens = _tokenize(query)
        if not query_tokens:
            return []

        df = Counter()
        for tokens in docs.values():
            for term in set(tokens):
                df[term] += 1
        n_docs = max(1, len(docs))

        def vectorize(tokens):
            tf = Counter(tokens)
            return {
                term: (count / max(1, len(tokens))) * math.log(1 + n_docs / (1 + df.get(term, 0)))
                for term, count in tf.items()
            }

        q_vec = vectorize(query_tokens)

        def cosine(v1, v2):
            common = set(v1) & set(v2)
            num = sum(v1[t] * v2[t] for t in common)
            denom = math.sqrt(sum(v ** 2 for v in v1.values())) * math.sqrt(sum(v ** 2 for v in v2.values()))
            return num / denom if denom else 0.0

        scored = []
        for lead_id, tokens in docs.items():
            score = cosine(q_vec, vectorize(tokens))
            if score > 0:
                scored.append((lead_id, score))
        scored.sort(key=lambda x: x[1], reverse=True)
        return [lead_id for lead_id, _ in scored[:top_k]]

    def _openai_embed_retrieve(self, api_key, query, leads, top_k=10):
        """Uses OpenAI embeddings for retrieval."""
        try:
            texts = [self._lead_document(lead) for lead in leads] + [query]
            resp = requests.post(
                "https://api.openai.com/v1/embeddings",
                headers={"Authorization": f"Bearer {api_key}"},
                json={"model": "text-embedding-3-small", "input": texts},
                timeout=20,
            )
            resp.raise_for_status()
            vectors = [row["embedding"] for row in resp.json()["data"]]
            *lead_vecs, query_vec = vectors

            def cosine(a, b):
                dot = sum(x * y for x, y in zip(a, b))
                na = math.sqrt(sum(x * x for x in a))
                nb = math.sqrt(sum(y * y for y in b))
                return dot / (na * nb) if na and nb else 0.0

            scored = [(lead.id, cosine(vec, query_vec)) for lead, vec in zip(leads, lead_vecs)]
            scored.sort(key=lambda x: x[1], reverse=True)
            return [lead_id for lead_id, _ in scored[:top_k]]
        except Exception as exc:  # noqa: BLE001
            _logger.warning("OpenAI embedding retrieval failed, falling back to TF-IDF: %s", exc)
            return self._local_tfidf_retrieve(query, leads, top_k)
    def _is_broad_lead_query(self, query):
        """Return True for queries that ask generally for leads."""
        normalized = " ".join(_tokenize(query))

        broad_queries = {
            "find leads",
            "show leads",
            "list leads",
            "get leads",
            "all leads",
            "show me leads",
            "find me leads",
            "give me leads",
            "display leads",
        }

        return normalized in broad_queries

    def _parse_lead_query(self, query):
        """Extract supported lead filters from a natural-language query.

        The returned domain always scopes structured lead searches to records
        created by the scraper. Unsupported concepts deliberately leave the
        query to the normal RAG retriever.
        """
        normalized = " ".join(_tokenize(query))
        tokens = set(normalized.split())
        domain = []
        is_structured = False

        if tokens.intersection(self.INDUSTRY_TERMS):
            domain.append(("ai_industry", "ilike", "Software / SaaS"))
            is_structured = True

        if re.search(r"\b(compan(?:y|ies)|business(?:es)?)\b", normalized):
            for size, size_domain in self.SIZE_DOMAINS.items():
                if size in tokens:
                    domain.extend(size_domain)
                    is_structured = True
                    break

        if self._is_broad_lead_query(query) or is_structured:
            domain.insert(0, self.SCRAPED_LEADS_DOMAIN)

        return domain, is_structured

    def retrieve(self, query, domain=None, top_k=10):
        Lead = self.env["crm.lead"].sudo()

        search_domain = list(domain or [])
        parsed_domain, is_structured = self._parse_lead_query(query)
        for clause in parsed_domain:
            if clause not in search_domain:
                search_domain.append(clause)

        leads = Lead.search(search_domain, limit=2000)

        if not leads:
            return Lead

    # Broad lead queries should return all scraped leads.
        if self._is_broad_lead_query(query):
            return leads

        api_key = self._get_api_key()

        if api_key and requests is not None:
            ids = self._openai_embed_retrieve(
                api_key,
                query,
                leads,
                top_k,
            )
        else:
            ids = self._local_tfidf_retrieve(
                query,
                leads,
                top_k,
            )

        # A structured filter can match leads even when its natural-language
        # terms are absent from the lead documents (for example, "large").
        # Keep RAG ranking where it has a signal, then return the filtered
        # candidates rather than dropping valid matches on a zero-score tie.
        if not ids and is_structured:
            return leads[:top_k]

        return Lead.browse(ids)

    def retrieve_with_discovery(self, query, domain=None, top_k=10):
        """Use local leads first, discovering web sources via BeautifulSoup only when none match."""
        leads = self.retrieve(query, domain=domain, top_k=top_k)
        if leads:
            return leads
        job = self.env["ai.scrape.job"].sudo().create({
            "name": f"Web discovery: {query[:60]}", "target_profile": query,
            "source_type": "discovery", "state": "running",
        })
        self.env["ai.scrape.service"].discover_and_scrape(job)
        job.state = "done"
        return self.retrieve(query, domain=domain, top_k=top_k)
   
    # ------------------------------------------------------------------
    # Generation
    # ------------------------------------------------------------------
    def _openai_generate(self, api_key, query, retrieved_leads, history):
        context_lines = [
            f"- Lead #{l.id}: {self._lead_document(l)}" for l in retrieved_leads
        ]
        system = (
            "You are a CRM sales assistant. Answer ONLY using the leads listed "
            "in the context. Cite lead numbers like [#123]. Be concise."
        )
        messages = [{"role": "system", "content": system}]
        for h in history[-6:]:
            messages.append({"role": h["role"], "content": h["content"]})
        messages.append({
            "role": "user",
            "content": f"Context leads:\n{chr(10).join(context_lines)}\n\nQuestion: {query}",
        })
        try:
            resp = requests.post(
                "https://api.openai.com/v1/chat/completions",
                headers={"Authorization": f"Bearer {api_key}"},
                json={"model": "gpt-4o-mini", "messages": messages, "temperature": 0.2},
                timeout=30,
            )
            resp.raise_for_status()
            return resp.json()["choices"][0]["message"]["content"]
        except Exception as exc:  # noqa: BLE001
            _logger.warning("OpenAI generation failed, falling back to templated answer: %s", exc)
            return self._templated_answer(query, retrieved_leads)

    def _templated_answer(self, query, retrieved_leads):
        if not retrieved_leads:
            return "I couldn't find any leads matching that request in the current corpus."
        lines = [f"Found {len(retrieved_leads)} lead(s) matching \"{query}\":"]
        for l in retrieved_leads:
            reason = f"industry={l.ai_industry or 'n/a'}, size={l.ai_employee_count or 'n/a'}, score={l.ai_score}"
            lines.append(f"- [#{l.id}] {l.partner_name or l.name} — {reason}")
        return "\n".join(lines)

    def answer(self, query, domain=None, history=None, top_k=10):
        history = history or []
        retrieved = self.retrieve_with_discovery(query, domain=domain, top_k=top_k)
        api_key = self._get_api_key()
        if api_key and requests is not None:
            text = self._openai_generate(api_key, query, retrieved, history)
        else:
            text = self._templated_answer(query, retrieved)
        return {
            "text": text,
            "cited_lead_ids": retrieved.ids,
        }

    def stream_answer(self, query, domain=None, history=None, top_k=10):
        result = self.answer(query, domain=domain, history=history, top_k=top_k)
        text = result["text"]
        chunk_size = 12
        for i in range(0, len(text), chunk_size):
            yield text[i:i + chunk_size]
        return
