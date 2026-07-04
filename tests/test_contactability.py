from models import Lead, RadarSource
from scoring import score_lead, would_send_lead


def build_source(
    priority: str = "high",
    *,
    require_contact_signal_for_digest: bool = False,
) -> RadarSource:
    return RadarSource.from_dict(
        {
            "id": f"test_{priority}",
            "type": "manual",
            "parser": "manual",
            "title": f"Test {priority}",
            "priority": priority,
            "enabled": True,
            "require_contact_signal_for_digest": require_contact_signal_for_digest,
        },
        source_kind="manual",
    )


def test_telegram_contact_bonus_added() -> None:
    lead = score_lead(
        Lead(title="Need Node.js bot dev, DM @clientname", text="Need Node.js bot dev, DM @clientname"),
        build_source(),
        {},
    )

    assert "telegram_username" in lead.contact_signals
    assert lead.contactability == "direct_contact"
    assert lead.actionability_bonus >= 12
    assert "direct_telegram_contact" in lead.actionability_reasons


def test_email_contact_bonus_added() -> None:
    lead = score_lead(
        Lead(
            title="Looking for automation dev",
            text="Looking for automation dev, email founder@example.com",
        ),
        build_source(),
        {},
    )

    assert "email" in lead.contact_signals
    assert lead.contactability == "direct_contact"
    assert lead.actionability_bonus >= 12
    assert "visible_email_contact" in lead.actionability_reasons


def test_external_apply_bonus_added() -> None:
    lead = score_lead(
        Lead(
            title="Need API integration dev",
            text="Apply here: https://jobs.lever.co/company/backend-platform",
        ),
        build_source(),
        {},
    )

    assert "external_apply_url" in lead.contact_signals
    assert lead.contactability == "external_apply"
    assert lead.actionability_bonus >= 8
    assert "external_apply_available" in lead.actionability_reasons


def test_company_without_domain_is_neutral() -> None:
    lead = score_lead(
        Lead(
            title="We are Acme AI and need API integration",
            text="We are Acme AI and need API integration",
        ),
        build_source(),
        {},
    )

    assert "company_domain" not in lead.contact_signals
    assert lead.actionability_bonus == 0
    assert "missing_contact" not in lead.reasons
    assert "no_contact_penalty" not in lead.reasons


def test_platform_only_link_marks_reason_without_bonus() -> None:
    lead = score_lead(
        Lead(
            title="Upwork job",
            text="Upwork job: https://www.upwork.com/jobs/~0123456789",
        ),
        build_source(),
        {},
    )

    assert lead.contactability == "platform_only"
    assert lead.actionability_bonus == 0
    assert "platform_only_link" in lead.actionability_reasons
    assert "direct_telegram_contact" not in lead.actionability_reasons


def test_missing_contact_is_neutral() -> None:
    lead = score_lead(
        Lead(
            title="Need TypeScript developer",
            text="Need TypeScript developer, backend API integration",
        ),
        build_source(),
        {},
    )

    assert lead.actionability_bonus == 0
    assert lead.contactability == "unknown"
    assert "missing_contact" not in lead.reasons
    assert "no_contact_penalty" not in lead.reasons
    assert "no_direct_contact_reject" not in lead.reasons


def test_digest_skips_platform_only_when_source_requires_contact_signal() -> None:
    source = build_source(require_contact_signal_for_digest=True)
    lead = score_lead(
        Lead(
            title="Marketplace aggregator post",
            text="Job mirror: https://www.upwork.com/jobs/~0123456789",
        ),
        source,
        {},
    )

    assert would_send_lead(lead, source, {}) is False
    assert "skipped_platform_only_no_contact" in lead.reasons
