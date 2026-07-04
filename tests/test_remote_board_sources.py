import json
from pathlib import Path

from collectors import FetchDiagnostics, FetchResult, _html_to_text, collect_source
from config import LOW_PRIORITY_SOURCES_PATH, _normalize_sources_file
from models import Lead, RadarSource
from scoring import score_lead, would_send_lead


FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures"

HN_FIXTURE = json.dumps(
    {
        "hits": [
            {
                "objectID": "thread001",
                "title": "Ask HN: Who is hiring? (July 2026)",
                "author": "whoishiring",
                "created_at": "2026-07-01T15:01:21Z"
            },
            {
                "objectID": "show001",
                "title": "Show HN: LiveComment Who Is Hiring Plugin",
                "author": "maker",
                "created_at": "2026-07-01T15:29:14Z"
            },
            {
                "objectID": "comment001",
                "story_title": "Ask HN: Who is hiring? (July 2026)",
                "comment_text": (
                    "Acme | Contract Node.js Telegram bot developer | Remote | "
                    "Apply: https://jobs.acme.dev/backend Email: founder@acme.dev"
                ),
                "url": "https://jobs.acme.dev/backend",
                "author": "hnfounder",
                "created_at": "2026-07-01T16:05:55Z"
            }
        ]
    }
)

GENERIC_JOB_RSS_FIXTURE = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0">
  <channel>
    <title>Remote Jobs</title>
    <item>
      <title>Senior Backend Engineer at Acme</title>
      <link>https://weworkremotely.com/remote-jobs/acme-senior-backend-engineer</link>
      <pubDate>Tue, 30 Jun 2026 10:00:00 GMT</pubDate>
      <description><![CDATA[
        <p>Contract backend automation role.</p>
        <p><a href="https://jobs.acme.dev/apply/backend">Apply now</a></p>
      ]]></description>
    </item>
  </channel>
</rss>
"""

HIMALAYAS_FIXTURE = (FIXTURES_DIR / "himalayas_api_current_sample.json").read_text(encoding="utf-8")

JOBICY_FIXTURE = json.dumps(
    {
        "jobs": [
            {
                "jobTitle": "Part-time TypeScript API Developer",
                "companyName": "Jobicy Labs",
                "description": "Part-time API integration and backend automation support.",
                "apply_url": "https://jobicy.com/jobs/typescript-api-developer/apply",
                "job_url": "https://jobicy.com/jobs/typescript-api-developer",
                "jobGeo": "Anywhere",
                "salary": "USD 45-65/hr",
                "tags": ["TypeScript", "API"],
                "category": "Dev",
                "published_at": "2026-06-30T07:00:00Z",
            }
        ]
    }
)

REMOTEOK_FIXTURE = json.dumps(
    [
        {"legal": "metadata row"},
        {
            "id": 99,
            "position": "Contract Node.js Automation Engineer",
            "company": "RemoteOK Labs",
            "description": "Contract API automation and backend workflow role",
            "url": "https://remoteok.com/remote-jobs/99",
            "tags": ["Node.js", "API", "Automation"],
            "location": "Worldwide",
            "salary_min": 80,
            "salary_max": 120,
            "salary_currency": "USD",
            "date": "2026-06-30T06:00:00Z",
        },
    ]
)

FIXTURE_COLLECTION_SETTINGS = {"max_items_per_source": 50, "scan_lookback_hours": 0}

REMOTE_BOARD_SOURCE_IDS = [
    "hn_who_is_hiring",
    "hn_contract_remote_search",
    "weworkremotely_programming_rss",
    "weworkremotely_fullstack_rss",
    "remotive_software_dev_rss",
    "himalayas_contract_remote_api",
    "himalayas_part_time_remote_api",
    "jobicy_remote_dev",
    "remoteok_api",
]

FIRST_BATCH_REMOTE_BOARD_SOURCE_IDS = {
    "hn_who_is_hiring",
    "weworkremotely_programming_rss",
    "himalayas_contract_remote_api",
}


def build_source(**overrides: object) -> RadarSource:
    payload = {
        "id": "test_source",
        "type": "rss",
        "parser": "generic_job_rss",
        "title": "Test source",
        "url": "https://example.com/feed",
        "priority": "low",
        "enabled": False,
        "source_status": "test_later",
        "requires_account": False,
        "source_base": 5,
        "min_score": 1,
    }
    payload.update(overrides)
    return RadarSource.from_dict(payload, source_kind="web_sources")


def test_hn_algolia_parser_extracts_fields(monkeypatch) -> None:
    def fake_http_get(*_args, **_kwargs) -> FetchResult:
        return FetchResult(text=HN_FIXTURE, content_type="application/json", diagnostics=FetchDiagnostics())

    monkeypatch.setattr("collectors._http_get", fake_http_get)
    outcome = collect_source(
        build_source(
            id="hn_who_is_hiring",
            type="hn_algolia",
            parser="hn_algolia",
            url="https://hn.algolia.com/api/v1/search_by_date",
            query="Ask HN: Who is hiring?",
            source_base=10,
            min_score=70,
        ),
        FIXTURE_COLLECTION_SETTINGS,
    )

    assert len(outcome.leads) == 1
    assert outcome.diagnostics["hn_thread_artifact"] == 1
    assert outcome.diagnostics["hn_show_or_news_artifact"] == 1

    lead = outcome.leads[0]
    assert lead.url == "https://jobs.acme.dev/backend"
    assert lead.author == "hnfounder"
    assert lead.title != "Ask HN: Who is hiring?"
    assert lead.raw_payload["hn_url"] == "https://news.ycombinator.com/item?id=comment001"
    assert "https://jobs.acme.dev/backend" in lead.raw_payload["external_urls"]


def test_generic_job_rss_parser_extracts_company_and_apply_url(monkeypatch) -> None:
    def fake_http_get(*_args, **_kwargs) -> FetchResult:
        return FetchResult(text=GENERIC_JOB_RSS_FIXTURE, content_type="application/rss+xml", diagnostics=FetchDiagnostics())

    monkeypatch.setattr("collectors._http_get", fake_http_get)
    outcome = collect_source(
        build_source(
            id="weworkremotely_programming_rss",
            parser="generic_job_rss",
            url="https://weworkremotely.com/categories/remote-programming-jobs.rss",
        ),
        FIXTURE_COLLECTION_SETTINGS,
    )

    lead = outcome.leads[0]
    assert lead.author == "Acme"
    assert lead.url == "https://jobs.acme.dev/apply/backend"
    assert lead.raw_payload["company"] == "Acme"
    assert lead.raw_payload["apply_url"] == "https://jobs.acme.dev/apply/backend"


def test_himalayas_api_parser_extracts_company_salary_and_tags(monkeypatch) -> None:
    def fake_http_get(*_args, **_kwargs) -> FetchResult:
        return FetchResult(text=HIMALAYAS_FIXTURE, content_type="application/json", diagnostics=FetchDiagnostics())

    monkeypatch.setattr("collectors._http_get", fake_http_get)
    outcome = collect_source(
        build_source(
            id="himalayas_contract_remote_api",
            type="himalayas_api",
            parser="himalayas_api",
            url="https://himalayas.app/jobs/api",
            params={"employment_type": "Contractor"},
        ),
        FIXTURE_COLLECTION_SETTINGS,
    )

    lead = outcome.leads[0]
    assert lead.author == "Acme Remote"
    assert lead.url == "https://himalayas.app/jobs/contract-nodejs-automation-engineer/apply"
    assert lead.budget == "USD 80-120/hour"
    assert lead.raw_payload["company_website"] == ""
    assert lead.raw_payload["employment_type"] == "Contractor"
    assert lead.raw_payload["location"] == "Worldwide"
    assert lead.raw_payload["timezone"] == "UTC-5, UTC+2"
    assert lead.raw_payload["tags"] == ["Node.js", "TypeScript", "Automation"]


def test_html_cleanup_helper_preserves_himalayas_content() -> None:
    sample = (
        "Category: IT Services <br><br><div><b>Onsite/ Hybrid/ Remote:</b>Remote (EST Work Hours)</div>"
        "<div><b>Rate Range:</b>Upto $80/hr W2 or $88/hr C2C</div>"
        "<div><b>Work Authorization:</b>GC, USC, H1B</div>"
        "<h3>Must Have:</h3><ul><li>React</li><li>TypeScript</li></ul>"
    )

    cleaned = _html_to_text(sample)

    for marker in ("<br>", "<div>", "<b>", "<h3>", "<ul>", "<li>"):
        assert marker not in cleaned
    for snippet in ("IT Services", "Remote", "React", "TypeScript", "Rate Range", "Work Authorization"):
        assert snippet in cleaned


def test_himalayas_api_parser_cleans_html_description(monkeypatch) -> None:
    html_payload = json.dumps(
        {
            "jobs": [
                {
                    "title": "Senior Full Stack Engineer - AI & Emerging Technology",
                    "company": {"name": "Acme Staffing"},
                    "description": (
                        "Category: IT Services <br><br><div><b>Onsite/ Hybrid/ Remote:</b>Remote (EST Work Hours)</div>"
                        "<div><b>Rate Range:</b>Upto $80/hr W2 or $88/hr C2C</div>"
                        "<div><b>Work Authorization:</b>GC, USC, H1B</div>"
                        "<h3>Must Have:</h3><ul><li>React</li><li>TypeScript</li></ul>"
                    ),
                    "applicationLink": "https://himalayas.app/jobs/staffing-role/apply",
                    "employmentType": "Contractor",
                    "published_at": "2026-07-03T18:31:57Z",
                }
            ]
        }
    )

    def fake_http_get(*_args, **_kwargs) -> FetchResult:
        return FetchResult(text=html_payload, content_type="application/json", diagnostics=FetchDiagnostics())

    monkeypatch.setattr("collectors._http_get", fake_http_get)
    outcome = collect_source(
        build_source(
            id="himalayas_contract_remote_api",
            type="himalayas_api",
            parser="himalayas_api",
            url="https://himalayas.app/jobs/api",
            params={"employment_type": "Contractor"},
        ),
        FIXTURE_COLLECTION_SETTINGS,
    )

    lead = outcome.leads[0]
    assert "<" not in lead.text
    assert "Remote" in lead.text
    assert "React" in lead.text
    assert "TypeScript" in lead.text
    assert "Work Authorization" in lead.text


def test_jobicy_api_parser_extracts_urls_and_location(monkeypatch) -> None:
    def fake_http_get(*_args, **_kwargs) -> FetchResult:
        return FetchResult(text=JOBICY_FIXTURE, content_type="application/json", diagnostics=FetchDiagnostics())

    monkeypatch.setattr("collectors._http_get", fake_http_get)
    outcome = collect_source(
        build_source(
            id="jobicy_remote_dev",
            type="jobicy_api",
            parser="jobicy_api",
            url="https://jobicy.com/api/v2/remote-jobs",
            params={"tag": "dev"},
        ),
        FIXTURE_COLLECTION_SETTINGS,
    )

    lead = outcome.leads[0]
    assert lead.author == "Jobicy Labs"
    assert lead.url == "https://jobicy.com/jobs/typescript-api-developer/apply"
    assert lead.raw_payload["job_url"] == "https://jobicy.com/jobs/typescript-api-developer"
    assert lead.raw_payload["location"] == "Anywhere"
    assert lead.budget == "USD 45-65/hr"


def test_remoteok_api_parser_skips_metadata_row(monkeypatch) -> None:
    def fake_http_get(*_args, **_kwargs) -> FetchResult:
        return FetchResult(text=REMOTEOK_FIXTURE, content_type="application/json", diagnostics=FetchDiagnostics())

    monkeypatch.setattr("collectors._http_get", fake_http_get)
    outcome = collect_source(
        build_source(
            id="remoteok_api",
            type="api",
            parser="remoteok_api",
            url="https://remoteok.com/api",
        ),
        FIXTURE_COLLECTION_SETTINGS,
    )

    assert len(outcome.leads) == 1
    lead = outcome.leads[0]
    assert lead.author == "RemoteOK Labs"
    assert lead.raw_payload["tags"] == ["Node.js", "API", "Automation"]
    assert lead.budget == "USD 80-120"


def test_remote_board_sources_present_with_first_batch_overrides() -> None:
    low_priority = _normalize_sources_file(LOW_PRIORITY_SOURCES_PATH, "low")
    sources = {source.id: source for source in low_priority["items"]}

    assert len(low_priority["items"]) == len(sources)
    assert sorted(source_id for source_id in sources if source_id in REMOTE_BOARD_SOURCE_IDS) == sorted(REMOTE_BOARD_SOURCE_IDS)
    assert "jobicy_api" not in sources
    assert "weworkremotely_rss" not in sources

    for source_id in REMOTE_BOARD_SOURCE_IDS:
        source = sources[source_id]
        assert source.raw_config["requires_account"] is False
        if source_id in FIRST_BATCH_REMOTE_BOARD_SOURCE_IDS:
            assert source.enabled is True
            assert source.raw_config["source_status"] == "active_test"
            assert source.raw_config["first_batch"] is True
        else:
            assert source.enabled is False
            assert source.raw_config["source_status"] == "test_later"
            assert "first_batch" not in source.raw_config


def test_remote_board_contract_signal_required_without_very_strong_override() -> None:
    source = build_source(
        id="remotive_software_dev_rss",
        parser="generic_job_rss",
        require_contract_or_freelance_signal=True,
        min_score=1,
    )
    lead = score_lead(
        Lead(
            title="Backend API engineer",
            text="Remote backend API integration role for internal platform",
            url="https://example.com/job",
            author="Acme",
        ),
        source,
        {},
    )

    assert would_send_lead(lead, source, {}) is False
    assert "requires_contract_or_freelance_signal" in lead.reasons


def test_remote_board_very_strong_profile_override_can_pass_without_contract_signal() -> None:
    source = build_source(
        id="remotive_software_dev_rss",
        parser="generic_job_rss",
        require_contract_or_freelance_signal=True,
        min_score=1,
    )
    lead = score_lead(
        Lead(
            title="Node.js TypeScript backend API automation workflow engineer",
            text="Build backend API integrations, parser automation, and webhook services.",
            url="https://example.com/job",
            author="Acme",
        ),
        source,
        {},
    )

    assert "very_strong_profile_match" in lead.reasons
    assert would_send_lead(lead, source, {}) is True
