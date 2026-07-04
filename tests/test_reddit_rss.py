from pathlib import Path

import collectors
from collectors import FetchDiagnostics, FetchResult, collect_source
from config import LOW_PRIORITY_SOURCES_PATH, _normalize_sources_file
from models import Lead, RadarSource
from scoring import score_lead, would_send_lead


FIXTURE_PATH = Path(__file__).resolve().parent / "fixtures" / "reddit_rss_sample.xml"
FIXTURE_COLLECTION_SETTINGS = {"max_items_per_source": 50, "scan_lookback_hours": 0}

REDDIT_SOURCE_IDS = [
    "reddit_forhire_hiring_rss",
    "reddit_forhire_contract_rss",
    "reddit_jobbit_hiring_rss",
    "reddit_hiring_new_rss",
    "reddit_remotejobs_new_rss",
    "reddit_remotework_new_rss",
    "reddit_freelance_forhire_rss",
    "reddit_slavelabour_hiring_rss",
    "reddit_startups_dev_search_rss",
    "reddit_saas_dev_search_rss",
    "reddit_webdev_hiring_rss",
    "reddit_node_hiring_rss",
    "reddit_typescript_hiring_rss",
    "reddit_entrepreneur_dev_search_rss",
    "reddit_smallbusiness_automation_rss",
    "reddit_nocode_automation_rss",
    "reddit_webscraping_jobs_rss",
    "reddit_web3_jobs_rss",
]

FIRST_BATCH_REDDIT_SOURCE_IDS = {
    "reddit_forhire_hiring_rss",
    "reddit_jobbit_hiring_rss",
}

STRICT_REDDIT_SOURCE_IDS = {
    "reddit_slavelabour_hiring_rss",
    "reddit_smallbusiness_automation_rss",
    "reddit_nocode_automation_rss",
    "reddit_web3_jobs_rss",
}


def build_reddit_source(**overrides: object) -> RadarSource:
    payload = {
        "id": "reddit_forhire_hiring_rss",
        "type": "rss",
        "platform": "reddit",
        "parser": "reddit_rss",
        "title": "Reddit test source",
        "url": "https://www.reddit.com/r/forhire/search.rss?q=%5BHiring%5D&restrict_sr=1&sort=new",
        "priority": "low",
        "enabled": False,
        "source_status": "test_later",
        "requires_account": False,
        "lookback_hours": 24,
        "max_items_per_run": 25,
        "source_base": 10,
        "min_score": 60,
        "no_auto_dm": True,
    }
    payload.update(overrides)
    return RadarSource.from_dict(payload, source_kind="web_sources")


def test_reddit_rss_collect_route_and_extracts_fields(monkeypatch) -> None:
    fixture_text = FIXTURE_PATH.read_text(encoding="utf-8")

    def fake_http_get(*_args, **_kwargs) -> FetchResult:
        return FetchResult(
            text=fixture_text,
            content_type="application/atom+xml",
            diagnostics=FetchDiagnostics(),
        )

    monkeypatch.setattr("collectors._http_get", fake_http_get)

    outcome = collect_source(build_reddit_source(lookback_hours=0), FIXTURE_COLLECTION_SETTINGS)

    assert len(outcome.leads) == 1
    lead = outcome.leads[0]
    assert lead.url == "https://www.reddit.com/r/forhire/comments/abc123/hiring_need_nodejs_typescript_automation/"
    assert lead.author == "founder_automation"
    assert lead.raw_payload["platform"] == "reddit"
    assert lead.raw_payload["parser"] == "reddit_rss"
    assert lead.raw_payload["source_id"] == "reddit_forhire_hiring_rss"
    assert lead.raw_payload["subreddit"] == "forhire"
    assert lead.raw_payload["reddit_permalink"] == lead.url
    assert "https://t.me/founderautomation" in lead.raw_payload["external_urls"]
    assert "https://jobs.acme.dev/apply/backend-automation" in lead.raw_payload["external_urls"]
    assert outcome.diagnostics["items_after_date_filter"] == 1


def test_reddit_rss_scoring_uses_reddit_author_as_weak_contact_path(monkeypatch) -> None:
    fixture_text = FIXTURE_PATH.read_text(encoding="utf-8")

    def fake_http_get(*_args, **_kwargs) -> FetchResult:
        return FetchResult(
            text=fixture_text,
            content_type="application/atom+xml",
            diagnostics=FetchDiagnostics(),
        )

    monkeypatch.setattr("collectors._http_get", fake_http_get)

    lead = collect_source(build_reddit_source(lookback_hours=0), FIXTURE_COLLECTION_SETTINGS).leads[0]
    scored = score_lead(lead, build_reddit_source(), {})

    assert "reddit_author" in scored.contact_signals
    assert "reddit_author_reachable" in scored.actionability_reasons
    assert scored.contactability == "direct_contact"
    assert scored.actionability_bonus == 15


def test_reddit_author_only_bonus_is_six_points() -> None:
    lead = score_lead(
        Lead(
            title="[Hiring] Need backend API contractor",
            text="Looking for a developer for a paid automation MVP.",
            url="https://www.reddit.com/r/forhire/comments/abc123/backend_api_contractor/",
            author="hiring_founder",
        ),
        build_reddit_source(),
        {},
    )

    assert lead.contact_signals == ["reddit_author"]
    assert lead.actionability_bonus == 6
    assert lead.actionability_reasons == ["reddit_author_reachable"]


def test_reddit_sources_are_present_with_first_batch_overrides() -> None:
    low_priority = _normalize_sources_file(LOW_PRIORITY_SOURCES_PATH, "low")
    sources = {source.id: source for source in low_priority["items"]}

    assert sorted(source_id for source_id in sources if source_id in REDDIT_SOURCE_IDS) == sorted(REDDIT_SOURCE_IDS)

    for source_id in REDDIT_SOURCE_IDS:
        source = sources[source_id]
        assert source.parser_type == "reddit_rss"
        assert source.source_type == "rss"
        assert source.raw_config["platform"] == "reddit"
        assert source.raw_config["requires_account"] is False
        assert source.raw_config["no_auto_dm"] is True
        assert source.raw_config["max_items_per_run"] == 25
        assert source.raw_config["lookback_hours"] == 24

        if source_id in FIRST_BATCH_REDDIT_SOURCE_IDS:
            assert source.enabled is True
            assert source.raw_config["source_status"] == "active_test"
            assert source.raw_config["first_batch"] is True
        else:
            assert source.enabled is False
            assert source.raw_config["source_status"] == "test_later"
            assert "first_batch" not in source.raw_config

        if source_id in STRICT_REDDIT_SOURCE_IDS:
            assert source.raw_config["source_base"] == 5
            assert source.min_score == 70
            assert source.raw_config["require_strong_profile_match"] is True
        else:
            assert source.raw_config["source_base"] == 10
            assert source.min_score == 60

    assert sources["reddit_jobbit_hiring_rss"].url == "https://www.reddit.com/r/jobbit/new/.rss"
    assert sources["reddit_jobbit_hiring_rss"].raw_config["required_title_markers"] == ["[HIRING]"]
    assert sources["reddit_jobbit_hiring_rss"].raw_config["allow_empty_result"] is True


def test_require_strong_profile_match_blocks_noisy_reddit_source_without_backend_fit() -> None:
    source = build_reddit_source(
        id="reddit_web3_jobs_rss",
        source_base=5,
        min_score=70,
        require_strong_profile_match=True,
    )
    lead = Lead(
        title="Paid contractor needed for community moderation",
        text="Hiring a part-time community lead for surveys and outreach.",
        url="https://www.reddit.com/r/hiring/comments/example/community_moderation/",
        author="community_founder",
    )
    lead = score_lead(lead, source, {})

    assert would_send_lead(lead, source, {}) is False
    assert "requires_strong_profile_match" in lead.reasons


def test_reddit_for_hire_self_promo_post_is_rejected_from_digest() -> None:
    source = build_reddit_source()
    lead = score_lead(
        Lead(
            title="[For Hire] Python Backend & Data Engineer",
            text="Available for work. Hire me for FastAPI, ETL, AWS, and backend automation.",
            url="https://www.reddit.com/r/forhire/comments/example/for_hire_python_backend/",
            author="seller_engineer",
            budget="$15/hr",
            raw_payload={"platform": "reddit", "via": "reddit_rss"},
        ),
        source,
        {},
    )

    assert lead.status == "rejected"
    assert "seller_self_promo_intent" in lead.reasons
    assert would_send_lead(lead, source, {}) is False


def test_reddit_hiring_nodejs_telegram_bot_post_can_pass() -> None:
    source = build_reddit_source()
    lead = score_lead(
        Lead(
            title="[Hiring] Need Node.js Telegram bot developer",
            text="Looking for a contractor to build a Telegram bot with Node.js, webhooks, and API integrations. Budget $800.",
            url="https://www.reddit.com/r/forhire/comments/example/hiring_telegram_bot/",
            author="hiring_founder",
            raw_payload={"platform": "reddit", "via": "reddit_rss"},
        ),
        source,
        {},
    )

    assert "hiring_intent_detected" in lead.reasons
    assert lead.score >= 60
    assert would_send_lead(lead, source, {}) is True


def test_reddit_business_development_lead_generation_post_is_not_high_score() -> None:
    source = build_reddit_source()
    lead = score_lead(
        Lead(
            title="[Hiring] Business Development Manager",
            text="Need a business development manager for lead generation, CRM follow-up, and outreach automation. Budget $500.",
            url="https://www.reddit.com/r/forhire/comments/example/business_development_manager/",
            author="sales_founder",
            raw_payload={"platform": "reddit", "via": "reddit_rss"},
        ),
        source,
        {},
    )

    assert lead.status == "rejected"
    assert "sales_role_mismatch" in lead.reasons
    assert would_send_lead(lead, source, {}) is False


def test_jobbit_new_feed_uses_local_hiring_title_filter(monkeypatch) -> None:
    fixture_text = FIXTURE_PATH.read_text(encoding="utf-8")

    def fake_http_get(*_args, **_kwargs) -> FetchResult:
        return FetchResult(
            text=fixture_text,
            content_type="application/atom+xml",
            diagnostics=FetchDiagnostics(),
        )

    monkeypatch.setattr("collectors._http_get", fake_http_get)

    outcome = collect_source(
        build_reddit_source(
            id="reddit_jobbit_hiring_rss",
            url="https://www.reddit.com/r/jobbit/new/.rss",
            required_title_markers=["[HIRING]"],
            allow_empty_result=True,
            lookback_hours=0,
        ),
        FIXTURE_COLLECTION_SETTINGS,
    )

    assert len(outcome.leads) == 1


def test_reddit_allow_empty_result_treats_filtered_empty_feed_as_ok(monkeypatch) -> None:
    fixture_text = FIXTURE_PATH.read_text(encoding="utf-8").replace("[Hiring]", "[For Hire]")

    def fake_http_get(*_args, **_kwargs) -> FetchResult:
        return FetchResult(
            text=fixture_text,
            content_type="application/atom+xml",
            diagnostics=FetchDiagnostics(),
        )

    monkeypatch.setattr("collectors._http_get", fake_http_get)

    outcome = collect_source(
        build_reddit_source(
            id="reddit_jobbit_hiring_rss",
            url="https://www.reddit.com/r/jobbit/new/.rss",
            required_title_markers=["[HIRING]"],
            allow_empty_result=True,
            lookback_hours=0,
        ),
        FIXTURE_COLLECTION_SETTINGS,
    )

    assert outcome.leads == []
    assert outcome.diagnostics["items_after_date_filter"] == 0


def test_reddit_user_agent_is_descriptive() -> None:
    headers = collectors._build_navigation_headers(build_reddit_source(), {"web": {}})

    assert headers["User-Agent"] == "RadarBot/0.1 freelance-lead-monitor contact:local"


def test_reddit_429_uses_persistent_exponential_cooldown(tmp_path, monkeypatch) -> None:
    source = build_reddit_source(id="reddit_jobbit_hiring_rss")
    runtime_path = tmp_path / "collector_runtime_state.json"
    monkeypatch.setattr(collectors, "_RUNTIME_STATE_PATH", runtime_path)
    monkeypatch.setattr(collectors, "_RUNTIME_STATE_CACHE", None)
    monkeypatch.setattr("collectors.time.time", lambda: 1_000.0)

    first = collectors._apply_rate_limit_cooldown(source)
    second = collectors._apply_rate_limit_cooldown(source)
    third = collectors._apply_rate_limit_cooldown(source)

    assert first == "1970-01-01T01:16:40+00:00"
    assert second == "1970-01-01T06:16:40+00:00"
    assert third == "1970-01-02T00:16:40+00:00"
    assert collectors._get_consecutive_rate_limit_count(source) == 3


def test_reddit_active_cooldown_skips_http_request(tmp_path, monkeypatch) -> None:
    source = build_reddit_source(id="reddit_jobbit_hiring_rss")
    runtime_path = tmp_path / "collector_runtime_state.json"
    monkeypatch.setattr(collectors, "_RUNTIME_STATE_PATH", runtime_path)
    monkeypatch.setattr(collectors, "_RUNTIME_STATE_CACHE", None)
    monkeypatch.setattr("collectors.time.time", lambda: 2_000.0)
    collectors._apply_rate_limit_cooldown(source)

    def fail_request(*_args, **_kwargs):
        raise AssertionError("HTTP request should be skipped during active cooldown")

    monkeypatch.setattr("collectors._request_with_retries", fail_request)

    try:
        collectors._http_get(source.url, source, {"web": {}}, headers={"Accept": "application/rss+xml"})
    except collectors.CollectionError as exc:
        assert exc.code == "rate_limited"
        assert exc.diagnostics["skipped_due_to_cooldown"] is True
        assert exc.diagnostics["consecutive_rate_limited"] == 1
    else:
        raise AssertionError("Expected rate_limited CollectionError")


def test_reddit_not_modified_is_treated_as_success_empty(monkeypatch) -> None:
    def fake_http_get(*_args, **_kwargs) -> FetchResult:
        return FetchResult(
            text="",
            content_type="application/atom+xml",
            diagnostics=FetchDiagnostics(not_modified=True),
        )

    monkeypatch.setattr("collectors._http_get", fake_http_get)

    outcome = collect_source(build_reddit_source(lookback_hours=0), FIXTURE_COLLECTION_SETTINGS)

    assert outcome.leads == []
    assert outcome.diagnostics["not_modified"] is True
