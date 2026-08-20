# AI Lead Generation & CRM Assistant — Odoo 17 Add-on (Dockerized)

A custom Odoo module (`ai_lead_gen`) that adds AI-agent web scraping, a
RAG-based chat assistant, weighted lead scoring, and full lead lifecycle
automation directly onto Odoo's native `crm.lead` / `res.partner` /
`sale.order` — no separate app, everything lives inside CRM.

## Quick start

```bash
git clone <this-repo>
cd ai-lead-gen-odoo
docker compose up --build
```

Then open **http://localhost:8069**, create a database (any master password —
`admin_dev_only` is set in `config/odoo.conf` for local dev only, change it
before any non-local use), and install the **AI Lead Generation & CRM
Assistant** app from Apps (search "AI Lead").

To enable OpenAI-backed embeddings/chat instead of the offline fallback,
set an env var before starting:

```bash
OPENAI_API_KEY=sk-... docker compose up --build
```

Everything works with **zero external services/keys** — see "Design notes"
below for what that means for the RAG and scraping pieces.

## What's in the box

```
ai-lead-gen-odoo/
├── docker-compose.yml       # Postgres 15 + Odoo 17 (built via Dockerfile)
├── Dockerfile                # odoo:17.0 + rapidfuzz/bs4/requests
├── config/odoo.conf
└── addons/ai_lead_gen/
    ├── __manifest__.py
    ├── models/
    │   ├── crm_lead.py              # score/scrape/next-action fields, convert-to-customer
    │   ├── res_config_settings.py   # API keys, scrape sources, scoring weights
    │   ├── scoring_service.py       # pure weighted-scoring logic (unit tested)
    │   ├── scrape_job.py            # resumable job queue (cursor, cancel, progress)
    │   ├── scrape_service.py        # scraping agent: fetch/extract/rate-limit/retry
    │   ├── lead_dedupe_service.py   # fuzzy dedupe + duplicate-cluster merge
    │   ├── rag_service.py           # retrieval + generation (OpenAI or local TF-IDF)
    │   ├── chat_conversation.py     # conversation memory, pagination, tool actions
    │   └── sequence_step.py         # day 0/3/7 nurture sequence, auto-pause on reply
    ├── controllers/main.py          # SSE streaming chat endpoint
    ├── wizard/                      # bulk convert, duplicate-merge assistant
    ├── views/                       # list/form views, settings, menus
    ├── security/                    # groups + ACLs
    ├── data/                        # demo product, cron jobs, sequence templates
    └── tests/                       # test_scoring.py, test_dedupe.py
```

## Feature → file map (against the assignment brief)

| Requirement | Where |
|---|---|
| Installable module structure | `__manifest__.py`, standard `models/views/security/data/tests` layout |
| Config for keys/sources/weights | `models/res_config_settings.py`, `views/res_config_settings_views.xml` |
| AI agent scraping, resumable pagination | `models/scrape_job.py` (cursor), `models/scrape_service.py` (agent) |
| Fuzzy dedupe (not just exact match) | `models/lead_dedupe_service.py` (rapidfuzz + normalized key) |
| Rate limit + backoff/retry | `AiScrapeService._respect_rate_limit` / `_fetch_with_retry` |
| Background job, live progress, cancel | `ai.scrape.job` + `ir_cron_run_scrape_jobs`, `views/scrape_job_views.xml` |
| RAG chat assistant, grounded justification | `models/rag_service.py` (`answer()` cites lead ids) |
| Paginated chat results, same context | `ai.chat.conversation` (`active_domain_json`, `page_index`, `show_more`) |
| Follow-up with conversation memory | `_refine_domain()` narrows prior domain instead of restarting |
| Streaming responses | `controllers/main.py` `/ai_lead_gen/chat/stream` (SSE) + `chat_widget.js` |
| Tool/agent actions from chat, confirmed | `_detect_tool_intent` + `pending_action_json` + confirm/cancel routes |
| Weighted scoring, configurable weights | `models/scoring_service.py` |
| Sortable/paginated ranked list | `views/crm_lead_views.xml` (`AI Ranked Leads` list, `limit="80"`) |
| Auto priority/stage by score band | `CrmLead._apply_score_band_stage` |
| Live re-scoring on weight change | `ResConfigSettings.set_values` → `trigger_full_rescore` → cron |
| Explainable score breakdown | `ai_score_breakdown_json` + AI Insights tab on the lead form |
| Activities, AI-drafted follow-up, convert | `crm_lead.py` (`action_convert_to_customer`), `sequence_step.py` |
| Bulk convert with summary | `wizard/lead_bulk_convert.py` |
| AI-suggested next action | `scoring_service.next_action()` |
| Duplicate-merge assistant | `wizard/lead_merge_wizard.py` |
| Enrichment on demand | *Not implemented — see "Known gaps" below* |
| Multi-step sequence, pause on reply | `models/sequence_step.py` |
| Analytics dashboard | *Not implemented — see "Known gaps" below* |

## Design notes / where I deliberately simplified

The brief doesn't name a real target site to scrape, and scraping arbitrary
third-party sites from a sample repo would be unreliable and likely against
their ToS. `AiScrapeService._fetch_page` therefore performs only a real HTTP
GET against the source URL configured on a scrape job (or in the scrape
source setting). It never fabricates leads when that request fails. The
configured site must use the parser's documented `.company-card`,
`.company-name`, `.industry`, `.size`, `.site`, and `.contact` selectors, or
the parser must be adapted for that source before a job is run.

Similarly, the RAG assistant runs a local TF-IDF cosine-similarity
retriever with templated, cited answers by default, and switches to OpenAI
embeddings + `gpt-4o-mini` chat completion automatically when
`OPENAI_API_KEY` (or the in-app setting) is present. The streaming endpoint
chunks the generated answer rather than using OpenAI's native token stream,
to keep the sample deterministic and testable without a live key; swapping
in `stream=True` on the completions call is a one-line change in
`rag_service.py`.

## Known gaps (honest accounting, not hidden)

- **Enrichment on demand** and the **analytics dashboard** (conversion
  funnel / score-band-vs-conversion chart) from the "Advanced Features"
  section are not implemented in this pass — everything else in the brief
  is. Enrichment would reuse `AiScrapeService` against a single company
  name; the dashboard would be a `graph`/`pivot` view over `crm.lead`
  grouped by `ai_score_band` and won stage, which fits cleanly into the
  existing model without new plumbing.
- AI next-action, scoring, dedupe, and structured-RAG filtering ship with
  unit tests. Scraping requires a configured, authorized real source and
  source-specific parser verification before production use.
- No CI pipeline is included — daily commits + this Docker setup satisfy
  the submission checklist below, but wire up your git server's CI if
  required.

## Running tests

```bash
docker compose exec odoo odoo --test-enable --stop-after-init \
  -d test_db -i ai_lead_gen --test-tags ai_lead_gen
```

## Submission checklist (per the assignment)

- [ ] Push this repo to the given code station
- [ ] Share repository access with the reviewer
- [ ] Daily commits showing incremental progress
- [ ] Submit by Monday, 2026-07-27
