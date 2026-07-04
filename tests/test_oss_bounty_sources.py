import json
from pathlib import Path

from collectors import FetchDiagnostics, FetchResult, _is_login_page, collect_source
from config import HIGH_PRIORITY_SOURCES_PATH, LOW_PRIORITY_SOURCES_PATH, _normalize_sources_file
from models import Lead, RadarSource
from scoring import score_lead


FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures"

GITHUB_FIXTURE = json.dumps(
    {
        "items": [
            {
                "title": "Reward for TypeScript Telegram bot automation",
                "body": (
                    "Paid bounty: $750 for Node.js automation and API integration. "
                    "Email founder@acme.dev Telegram https://t.me/acmefounder "
                    "Discord https://discord.gg/acme Docs https://acme.dev/spec"
                ),
                "html_url": "https://github.com/acme/radar/issues/42",
                "repository_url": "https://api.github.com/repos/acme/radar",
                "user": {"login": "acmefounder"},
                "labels": [{"name": "bounty"}, {"name": "automation"}],
                "created_at": "2026-06-30T09:00:00Z",
                "updated_at": "2026-06-30T10:00:00Z",
            }
        ]
    }
)

ALGORA_FIXTURE = """
<html>
  <body>
    <script id="__NEXT_DATA__" type="application/json">
      {
        "props": {
          "pageProps": {
            "bounties": [
              {
                "title": "Telegram bot API integration bounty",
                "description": "Build a TypeScript Telegram bot with webhook automation.",
                "amount": 1200,
                "currency": "USD",
                "issueUrl": "https://github.com/acme/radar/issues/77",
                "repoUrl": "https://github.com/acme/radar",
                "project": "Acme Radar",
                "tags": ["TypeScript", "automation"],
                "createdAt": "2026-06-30T12:00:00Z",
                "url": "https://algora.io/bounties/acme-radar-77"
              }
            ]
          }
        }
      }
    </script>
  </body>
</html>
"""

OPIRE_FIXTURE = (FIXTURES_DIR / "opire_rewards_api_sample.json").read_text(encoding="utf-8")

FIXTURE_COLLECTION_SETTINGS = {"max_items_per_source": 50, "scan_lookback_hours": 0}

EXPECTED_TEST_LATER_IDS = {
    "github_help_wanted_paid",
    "github_automation_bounty_issues",
    "github_web3_security_bounty_issues",
}

EXPECTED_FIRST_BATCH_IDS = {
    "opire_bounties",
    "github_bounty_issues",
    "github_telegram_bot_issues",
}

EXPECTED_MANUAL_IDS = {
    "algora_bounties": "Login wall confirmed during controlled dry-run; no auth/browser for MVP",
    "dework": "dao_browser_or_account_flow_possible",
    "gitcoin_bounties": "web3_wallet_account_flow_possible",
    "onlydust": "current_site_indicates_onlydust_chapter_closes_or_needs_manual_recheck",
}


def build_source(**overrides: object) -> RadarSource:
    payload = {
        "id": "test_source",
        "type": "github_search",
        "platform": "github",
        "parser": "github_issue",
        "title": "Test source",
        "url": "https://api.github.com/search/issues",
        "priority": "low",
        "enabled": False,
        "source_status": "test_later",
        "requires_account": False,
        "source_base": 6,
        "min_score": 1,
    }
    payload.update(overrides)
    return RadarSource.from_dict(payload, source_kind="web_sources")


def test_bounty_source_yaml_is_unique_with_first_batch_overrides() -> None:
    high_priority = _normalize_sources_file(HIGH_PRIORITY_SOURCES_PATH, "high")
    low_priority = _normalize_sources_file(LOW_PRIORITY_SOURCES_PATH, "low")
    sources = {source.id: source for source in [*high_priority["items"], *low_priority["items"]]}

    assert len(sources) == len(high_priority["items"]) + len(low_priority["items"])

    for source_id in EXPECTED_TEST_LATER_IDS:
        source = sources[source_id]
        assert source.enabled is False
        assert source.raw_config["source_status"] == "test_later"

    for source_id in EXPECTED_FIRST_BATCH_IDS:
        source = sources[source_id]
        assert source.enabled is True
        assert source.raw_config["source_status"] == "active_test"
        assert source.raw_config["first_batch"] is True

    for source_id, reason in EXPECTED_MANUAL_IDS.items():
        source = sources[source_id]
        assert source.enabled is False
        field_name = "disabled_reason" if source_id == "algora_bounties" else "reason"
        assert source.raw_config[field_name] == reason

    assert sources["algora_bounties"].raw_config["source_status"] == "manual_later"
    assert sources["dework"].raw_config["source_status"] == "manual_later"
    assert sources["gitcoin_bounties"].raw_config["source_status"] == "manual_later"
    assert sources["onlydust"].raw_config["source_status"] == "archived_or_manual_later"


def test_github_issue_parser_extracts_fields_and_dedupes_across_queries(monkeypatch) -> None:
    calls: list[str] = []

    def fake_http_get(url, *_args, **_kwargs) -> FetchResult:
        calls.append(url)
        return FetchResult(text=GITHUB_FIXTURE, content_type="application/json", diagnostics=FetchDiagnostics())

    monkeypatch.setattr("collectors._http_get", fake_http_get)
    outcome = collect_source(
        build_source(
            id="github_bounty_issues",
            queries=["label:bounty language:TypeScript", "\"telegram bot\" \"paid\""],
        ),
        FIXTURE_COLLECTION_SETTINGS,
    )

    assert len(calls) == 2
    assert len(outcome.leads) == 1

    lead = outcome.leads[0]
    assert lead.url == "https://github.com/acme/radar/issues/42"
    assert lead.author == "acmefounder"
    assert lead.budget == "USD 750"
    assert lead.raw_payload["repo_url"] == "https://github.com/acme/radar"
    assert lead.raw_payload["repo_full_name"] == "acme/radar"
    assert lead.raw_payload["org_user"] == "acme"
    assert lead.raw_payload["labels"] == ["bounty", "automation"]
    assert lead.raw_payload["bounty_amount"] == 750
    assert "https://acme.dev/spec" in lead.raw_payload["external_urls"]
    assert "github_issue_or_repo" in lead.contact_signals
    assert "email" in lead.contact_signals
    assert "telegram" in lead.contact_signals
    assert "discord" in lead.contact_signals
    assert "project_domain" in lead.contact_signals


def test_github_json_issue_body_with_password_phrase_is_not_treated_as_login_page() -> None:
    body = json.dumps(
        {
            "items": [
                {
                    "title": "Web3 auth flow",
                    "body": "Implement wallet auth without email/password and document the login nonce flow.",
                }
            ]
        }
    )

    assert _is_login_page(
        "https://api.github.com/search/issues?q=label%3Abounty",
        body,
        "application/json",
    ) is False


def test_algora_bounty_parser_extracts_structured_fields(monkeypatch) -> None:
    def fake_http_get(*_args, **_kwargs) -> FetchResult:
        return FetchResult(text=ALGORA_FIXTURE, content_type="text/html", diagnostics=FetchDiagnostics())

    monkeypatch.setattr("collectors._http_get", fake_http_get)
    outcome = collect_source(
        build_source(
            id="algora_bounties",
            type="algora",
            platform="algora",
            parser="algora_bounty",
            url="https://algora.io/bounties",
        ),
        FIXTURE_COLLECTION_SETTINGS,
    )

    lead = outcome.leads[0]
    assert lead.title == "Telegram bot API integration bounty"
    assert lead.url == "https://github.com/acme/radar/issues/77"
    assert lead.author == "Acme Radar"
    assert lead.budget == "USD 1200"
    assert lead.raw_payload["currency"] == "USD"
    assert lead.raw_payload["issue_url"] == "https://github.com/acme/radar/issues/77"
    assert lead.raw_payload["repo_url"] == "https://github.com/acme/radar"
    assert lead.raw_payload["project"] == "Acme Radar"
    assert lead.raw_payload["labels"] == ["TypeScript", "automation"]
    assert lead.raw_payload["source_url"] == "https://algora.io/bounties/acme-radar-77"


def test_opire_bounty_parser_extracts_structured_fields(monkeypatch) -> None:
    def fake_http_get(*_args, **_kwargs) -> FetchResult:
        return FetchResult(text=OPIRE_FIXTURE, content_type="application/json", diagnostics=FetchDiagnostics())

    monkeypatch.setattr("collectors._http_get", fake_http_get)
    outcome = collect_source(
        build_source(
            id="opire_bounties",
            type="opire",
            platform="opire",
            parser="opire_bounty",
            url="https://api.opire.dev/rewards",
        ),
        FIXTURE_COLLECTION_SETTINGS,
    )

    lead = outcome.leads[0]
    assert lead.title == "Asynchronous Web APIs"
    assert lead.url == "https://github.com/uswriting/zeroperl/issues/7"
    assert lead.author == "uswriting"
    assert lead.budget == "USD 1500"
    assert lead.raw_payload["currency"] == "USD"
    assert lead.raw_payload["repo_url"] == "https://github.com/uswriting/zeroperl"
    assert lead.raw_payload["project"] == "uswriting"
    assert lead.raw_payload["labels"] == ["C"]


def test_github_issue_source_gets_weak_contact_bonus_from_repo_path() -> None:
    source = build_source(min_score=1)
    lead = score_lead(
        Lead(
            title="TypeScript automation contributor wanted",
            text="Bounty issue at https://github.com/acme/radar/issues/42 for API integration",
            url="https://github.com/acme/radar/issues/42",
            author="acmefounder",
        ),
        source,
        {},
    )

    assert "github" in lead.contact_signals
    assert lead.contactability == "company_visible"
    assert lead.actionability_bonus >= 10
    assert "github_contact_path" in lead.actionability_reasons


def test_toxic_web3_bounty_keywords_are_rejected() -> None:
    source = build_source(min_score=1)
    lead = score_lead(
        Lead(
            title="Need botnet for fake volume",
            text="Looking for spam attack automation and fake volume for token launch.",
            url="https://example.com/bad",
        ),
        source,
        {},
    )

    assert "botnet" in lead.risk_flags
    assert "fake volume" in lead.risk_flags
    assert "spam attack" in lead.risk_flags
