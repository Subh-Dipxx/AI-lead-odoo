# -*- coding: utf-8 -*-
{
    "name": "AI Lead Generation & CRM Assistant",
    "version": "17.0.1.0.3",
    "category": "Sales/CRM",
    "summary": "AI-powered lead scraping, RAG chat assistant, scoring, and lifecycle automation on top of Odoo CRM.",
    "description": """
AI Lead Generation & CRM Assistant Foundation
=============================================
Establishes the clean base structure, models, views, and services for AI lead generation.
""",
    "author": "Subhadip Guha Roy",
    "license": "LGPL-3",
    "depends": ["crm", "sale"],
    "external_dependencies": {
        "python": ["rapidfuzz", "beautifulsoup4", "requests"],
    },
    "data": [
        "security/security.xml",
        "security/ir.model.access.csv",
        "data/demo_product.xml",
        "data/ir_cron.xml",
        "data/sequence_data.xml",
        "views/res_config_settings_views.xml",
        "views/crm_lead_views.xml",
        "views/scrape_job_views.xml",
        "views/chat_views.xml",
        "views/sequence_views.xml",
        "views/menus.xml",
        "wizard/lead_bulk_convert_views.xml",
        "wizard/lead_merge_wizard_views.xml",
    ],
    "assets": {
        "web.assets_backend": [
            "ai_lead_gen/static/src/js/chat_widget.js",
            "ai_lead_gen/static/src/js/scrape_job_polling.js",
            "ai_lead_gen/static/src/xml/chat_templates.xml",
            "ai_lead_gen/static/src/css/chat.css",
        ],
    },
    "installable": True,
    "application": True,
}
