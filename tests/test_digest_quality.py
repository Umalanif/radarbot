from collectors import CollectionError, collect_sources
from models import Lead, RadarSource
from scoring import score_lead, would_send_lead


def build_source(**overrides: object) -> RadarSource:
    payload = {
        "id": "quality_source",
        "type": "rss",
        "parser": "generic_job_rss",
        "title": "Quality source",
        "url": "https://jobs.example.com/feed",
        "priority": "high",
        "enabled": True,
        "source_status": "active_test",
        "requires_account": False,
        "source_base": 20,
        "min_score": 60,
    }
    payload.update(overrides)
    return RadarSource.from_dict(payload, source_kind="web_sources")


def test_sales_closure_specialist_is_rejected_from_digest() -> None:
    source = build_source()
    lead = score_lead(
        Lead(
            title="Apollo + SmartLead.ai Sales Closure Specialist",
            text="Need a sales closer to run Apollo and SmartLead outreach, qualify leads, and close deals.",
            url="https://jobs.example.com/sales-closer",
            author="CloserCo",
        ),
        source,
        {},
    )

    assert lead.review_band == "reject"
    assert "sales_role_mismatch" in lead.reasons
    assert would_send_lead(lead, source, {}) is False


def test_support_ops_without_automation_is_rejected() -> None:
    source = build_source()
    lead = score_lead(
        Lead(
            title="Customer support setup for early stage DTC brand",
            text="Need help with Gorgias, Loop returns, and hiring support reps for daily support operations.",
            url="https://jobs.example.com/support-setup",
            author="SupportCo",
        ),
        source,
        {},
    )

    assert lead.review_band == "reject"
    assert "support_ops_without_automation_mismatch" in lead.reasons
    assert would_send_lead(lead, source, {}) is False


def test_manual_lead_generation_marketing_task_is_rejected() -> None:
    source = build_source()
    lead = score_lead(
        Lead(
            title="Project For Shamshad - Lead Generation",
            text="Need a lead generation task with B2B Marketing, prospect lists, manual research, LinkedIn leads, and email list building.",
            url="https://jobs.example.com/lead-generation-task",
            author="MarketOpsCo",
        ),
        source,
        {},
    )

    assert lead.review_band == "reject"
    assert "lead_generation_manual_marketing_mismatch" in lead.reasons
    assert would_send_lead(lead, source, {}) is False


def test_design_only_role_stays_manual_review_not_digest() -> None:
    source = build_source()
    lead = score_lead(
        Lead(
            title="UX Designer / Website Designer",
            text="Need a designer for a SaaS website redesign and Figma mockups.",
            url="https://jobs.example.com/design-only",
            author="DesignCo",
        ),
        source,
        {},
    )

    assert lead.review_band == "manual_review"
    assert "design_manual_review" in lead.reasons
    assert lead.status == "new"
    assert would_send_lead(lead, source, {}) is False


def test_no_code_builder_tasks_are_rejected() -> None:
    source = build_source()
    lead = score_lead(
        Lead(
            title="Tilda landing page setup",
            text="Need a fast Tilda landing page setup with a few copy changes.",
            url="https://jobs.example.com/tilda",
            author="BuilderCo",
        ),
        source,
        {},
    )

    assert lead.review_band == "reject"
    assert "no_code_builder_mismatch" in lead.reasons
    assert would_send_lead(lead, source, {}) is False


def test_creative_director_role_is_rejected_without_technical_scope() -> None:
    source = build_source()
    lead = score_lead(
        Lead(
            title="[Hiring] AI Creative Directors for Clothing Brands",
            text="Hiring creative directors for clothing brands, visual direction, brand campaign creative, and creative strategy.",
            url="https://jobs.example.com/creative-director-role",
            author="FashionBrandCo",
        ),
        source,
        {},
    )

    assert lead.review_band == "reject"
    assert "creative_director_role_mismatch" in lead.reasons
    assert would_send_lead(lead, source, {}) is False


def test_creative_director_role_with_ai_model_mentions_is_blocked_from_send() -> None:
    source = build_source()
    lead = score_lead(
        Lead(
            title="[Hiring] AI Creative Directors for Clothing Brands",
            text=(
                "Need creative directors for a streetwear clothing brand: reels, moodboards, portfolios, "
                "brand tone, AI image/video models, and campaign creative production. "
                "Contact https://jobs.example.com/creative-director-ai"
            ),
            url="https://jobs.example.com/creative-director-ai",
            author="FashionBrandCo",
        ),
        source,
        {},
    )

    assert "creative_director_or_clothing_brand" in lead.reasons
    assert "creative_director_technical_override" not in lead.reasons
    assert would_send_lead(lead, source, {}) is False


def test_creative_only_logo_design_is_rejected() -> None:
    source = build_source()
    lead = score_lead(
        Lead(
            title="Logo design only",
            text="Need a branding package with logo design and social media creatives.",
            url="https://jobs.example.com/logo",
            author="BrandCo",
        ),
        source,
        {},
    )

    assert lead.review_band == "reject"
    assert "creative_design_only_mismatch" in lead.reasons
    assert would_send_lead(lead, source, {}) is False


def test_whatsapp_template_noise_is_rejected_without_api_context() -> None:
    source = build_source()
    lead = score_lead(
        Lead(
            title="Template Chat WhatsApp Menghasilkan Uang",
            text="Need a WhatsApp template chat flow to help sell and earn money quickly.",
            url="https://jobs.example.com/whatsapp-template",
            author="MarketCo",
        ),
        source,
        {},
    )

    assert lead.review_band == "reject"
    assert "whatsapp_template_mismatch" in lead.reasons
    assert "low_context_non_english_mismatch" in lead.reasons
    assert would_send_lead(lead, source, {}) is False


def test_generic_long_term_role_becomes_manual_review() -> None:
    source = build_source()
    lead = score_lead(
        Lead(
            title="Full Stack Developer",
            text="Long-term role, full-time role, more than 6 months, looking for a senior engineer to join the team.",
            url="https://jobs.example.com/full-stack-role",
            author="RoleCo",
        ),
        source,
        {},
    )

    assert lead.review_band == "manual_review"
    assert "generic_role_mismatch" in lead.reasons
    assert "long_term_role_mismatch" in lead.reasons
    assert would_send_lead(lead, source, {}) is False


def test_us_staffing_work_authorization_role_becomes_manual_review() -> None:
    source = build_source()
    lead = score_lead(
        Lead(
            title="Senior Full Stack Engineer - AI & Emerging Technology",
            text=(
                "Remote (EST work hours). Duration: 12 months to start. "
                "Rate Range: Up to $80/hr W2 or $88/hr C2C. "
                "Work Authorization: GC, USC, H1B, valid EADs except OPT/CPT. "
                "Must have React, Next.js, TypeScript, Node.js, REST APIs, LLM integration, and RAG architecture. "
                "Apply https://himalayas.app/companies/acme/jobs/senior-full-stack-engineer"
            ),
            url="https://himalayas.app/companies/acme/jobs/senior-full-stack-engineer",
            author="Acme",
        ),
        source,
        {},
    )

    assert lead.review_band == "manual_review"
    assert "us_staffing_or_work_authorization_constraint" in lead.reasons
    assert "work_authorization_constraints_present" in lead.reasons
    assert would_send_lead(lead, source, {}) is False


def test_senior_fullstack_backend_mvp_project_stays_sendable() -> None:
    source = build_source()
    lead = score_lead(
        Lead(
            title="Senior Full Stack Backend Developer for AI MVP",
            text=(
                "Need a senior full stack engineer for a fixed-price freelance project to build an MVP with "
                "Node.js backend, REST API integrations, webhook automation, and an LLM/RAG workflow. "
                "Apply https://jobs.example.com/senior-fullstack-mvp"
            ),
            url="https://jobs.example.com/senior-fullstack-mvp",
            author="BuildCo",
        ),
        source,
        {},
    )

    assert lead.review_band == "digest"
    assert "generic_role_mismatch" not in lead.reasons
    assert "long_term_role_mismatch" not in lead.reasons
    assert would_send_lead(lead, source, {}) is True


def test_apollo_lead_generation_scraper_and_crm_enrichment_stays_relevant() -> None:
    source = build_source()
    lead = score_lead(
        Lead(
            title="Build Apollo lead generation scraper and CRM enrichment automation",
            text="Need a scraper plus CRM enrichment automation with API integration and backend workflow. Apply https://jobs.example.com/apollo-automation",
            url="https://jobs.example.com/apollo-automation",
            author="OpsCo",
        ),
        source,
        {},
    )

    assert lead.review_band in {"manual_review", "digest"}
    assert lead.status == "new"
    assert "lead_generation_manual_marketing_mismatch" not in lead.reasons
    assert "sales_role_mismatch" not in lead.reasons


def test_ai_creative_generation_workflow_with_api_and_asset_pipeline_stays_relevant() -> None:
    source = build_source()
    lead = score_lead(
        Lead(
            title="Build AI creative generation workflow with OpenAI API and asset pipeline",
            text="Need backend automation for image generation workflow, asset pipeline, API integration, and model orchestration. Apply https://jobs.example.com/creative-pipeline",
            url="https://jobs.example.com/creative-pipeline",
            author="CreativeOpsCo",
        ),
        source,
        {},
    )

    assert lead.review_band in {"manual_review", "digest"}
    assert lead.status == "new"
    assert "creative_director_role_mismatch" not in lead.reasons


def test_clothing_brand_asset_pipeline_api_workflow_is_allowed() -> None:
    source = build_source()
    lead = score_lead(
        Lead(
            title="Build AI image generation workflow API for clothing brand asset pipeline",
            text=(
                "Need a backend developer to build API integrations, workflow automation, and an asset pipeline "
                "for a clothing brand creative platform. Apply https://jobs.example.com/clothing-brand-api"
            ),
            url="https://jobs.example.com/clothing-brand-api",
            author="CreativeOpsCo",
        ),
        source,
        {},
    )

    assert "creative_director_or_clothing_brand" in lead.reasons
    assert "creative_director_technical_override" in lead.reasons
    assert would_send_lead(lead, source, {}) is True


def test_flipkart_order_automation_script_stays_digest() -> None:
    source = build_source()
    lead = score_lead(
        Lead(
            title="Flipkart Order Automation Script",
            text="Need a reliable automation script to process Flipkart orders via backend workflow and API sync. Apply https://ops.example.com/apply",
            url="https://ops.example.com/apply",
            author="OpsCo",
        ),
        source,
        {},
    )

    assert lead.review_band == "digest"
    assert "automation_task_match" in lead.reasons
    assert "api_integration_task_match" in lead.reasons
    assert would_send_lead(lead, source, {}) is True


def test_simpletexting_webhook_help_stays_digest() -> None:
    source = build_source()
    lead = score_lead(
        Lead(
            title="SimpleTexting webhook help",
            text="Need backend help with SimpleTexting webhook events, API integration, and CRM sync. Apply https://jobs.example.com/apply/webhooks",
            url="https://jobs.example.com/apply/webhooks",
            author="WebhookCo",
        ),
        source,
        {},
    )

    assert lead.review_band == "digest"
    assert "webhook_task_match" in lead.reasons
    assert "crm_workflow_task_match" in lead.reasons
    assert would_send_lead(lead, source, {}) is True


def test_whatsapp_business_api_chatbot_with_crm_integration_is_digest() -> None:
    source = build_source()
    lead = score_lead(
        Lead(
            title="WhatsApp Business API chatbot with CRM integration",
            text="Build a WhatsApp Business API chatbot with webhook routing, CRM sync, and backend automation. Apply https://jobs.example.com/whatsapp-bot",
            url="https://jobs.example.com/whatsapp-bot",
            author="ChatOpsCo",
        ),
        source,
        {},
    )

    assert lead.review_band == "digest"
    assert "bot_task_match" in lead.reasons
    assert "webhook_task_match" in lead.reasons
    assert would_send_lead(lead, source, {}) is True


def test_figma_to_react_implementation_is_not_auto_rejected() -> None:
    source = build_source()
    lead = score_lead(
        Lead(
            title="Figma to React/Next.js implementation",
            text="Need a developer to turn Figma into React and Next.js pages with API-backed forms. Apply https://jobs.example.com/figma-react",
            url="https://jobs.example.com/figma-react",
            author="FrontendCo",
        ),
        source,
        {},
    )

    assert lead.review_band in {"manual_review", "digest"}
    assert lead.status == "new"
    assert "no_code_builder_mismatch" not in lead.reasons


def test_arabic_dominant_technical_lead_is_not_sendable() -> None:
    source = build_source()
    lead = score_lead(
        Lead(
            title="Smart Educational Platform Development (Ilmak AI)",
            text=(
                "\u062a\u0637\u0648\u064a\u0631 \u0645\u0646\u0635\u0629 \u062a\u0639\u0644\u064a\u0645\u064a\u0629 \u0630\u0643\u064a\u0629 "
                "\u0628\u0627\u0633\u062a\u062e\u062f\u0627\u0645 Frappe \u0648 ERPNext \u0645\u0639 REST API integrations "
                "and Python automation for student workflows. Apply https://jobs.example.com/ilmak-ai"
            ),
            url="https://jobs.example.com/ilmak-ai",
            author="IlmakAI",
        ),
        source,
        {},
    )

    assert lead.review_band == "manual_review"
    assert "unsupported_language" in lead.reasons
    assert "language_detected_ar" in lead.reasons
    assert would_send_lead(lead, source, {}) is False


def test_russian_amocrm_automation_lead_stays_digest() -> None:
    source = build_source()
    lead = score_lead(
        Lead(
            title="Интеграция Telegram-канала с AmoCRM",
            text=(
                "Нужно разработать backend/API модуль и webhook automation для передачи сообщений из Telegram "
                "в AmoCRM. Apply https://jobs.example.com/amocrm-telegram"
            ),
            url="https://jobs.example.com/amocrm-telegram",
            author="OpsCo",
        ),
        source,
        {},
    )

    assert "unsupported_language" not in lead.reasons
    assert would_send_lead(lead, source, {}) is True


def test_mixed_russian_and_english_stack_words_stay_sendable() -> None:
    source = build_source()
    lead = score_lead(
        Lead(
            title="Разработка MVP на Next.js и Supabase",
            text=(
                "Нужно сделать MVP: backend/API, webhook routing, Supabase auth, cron jobs и Telegram notifications. "
                "Apply https://jobs.example.com/mvp-next-supabase"
            ),
            url="https://jobs.example.com/mvp-next-supabase",
            author="StartupCo",
        ),
        source,
        {},
    )

    assert "unsupported_language" not in lead.reasons
    assert would_send_lead(lead, source, {}) is True


def test_english_body_with_arabic_project_name_stays_sendable() -> None:
    source = build_source()
    lead = score_lead(
        Lead(
            title="Build backend for Noor \u0645\u0634\u0631\u0648\u0639 platform",
            text=(
                "Need an English-speaking developer to build backend APIs, webhook integrations, and workflow "
                "automation for the Noor project. Apply https://jobs.example.com/noor-platform"
            ),
            url="https://jobs.example.com/noor-platform",
            author="NoorCo",
        ),
        source,
        {},
    )

    assert "unsupported_language" not in lead.reasons
    assert would_send_lead(lead, source, {}) is True


def test_senior_fullstack_mvp_backend_task_can_still_send() -> None:
    source = build_source()
    lead = score_lead(
        Lead(
            title="Senior Full-Stack Engineer for startup MVP to production",
            text=(
                "Need a contract engineer to build backend APIs, webhook integrations, Supabase data sync, and "
                "automation for an MVP moving into production. Apply https://jobs.example.com/senior-mvp"
            ),
            url="https://jobs.example.com/senior-mvp",
            author="StartupCo",
        ),
        source,
        {},
    )

    assert "generic_role_mismatch" not in lead.reasons
    assert "long_term_role_mismatch" not in lead.reasons
    assert would_send_lead(lead, source, {}) is True


def test_rate_limited_source_is_reported_as_warning(monkeypatch) -> None:
    source = build_source(id="reddit_jobbit_hiring_rss")

    def fake_collect_source(_source, _settings):
        raise CollectionError(
            "rate_limited",
            diagnostics={
                "error_type": "rate_limited",
                "recommendation": "keep_active_test",
                "soft_failure": True,
                "cooldown_until": "2026-07-02T07:00:00+00:00",
            },
        )

    monkeypatch.setattr("collectors.collect_source", fake_collect_source)
    result = collect_sources([source], {})

    assert result["errors"] == []
    assert len(result["warnings"]) == 1
    assert result["reports"][0]["status"] == "warning"
    assert result["reports"][0]["error_code"] == "rate_limited"
