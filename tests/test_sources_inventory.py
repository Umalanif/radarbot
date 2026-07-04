from config import load_config
from main import (
    _build_source_inventory_records,
    _filter_source_inventory_records,
    main,
)


def test_inventory_includes_archived_marketplace_layer_but_not_runtime_sources() -> None:
    config = load_config()
    runtime_source_ids = {source.id for source in config["sources"]["all"]}
    archived_source_ids = {source.id for source in config["sources"]["archived"]}
    inventory_source_ids = {source.id for source in config["sources"]["inventory"]}

    assert "upwork_web_scraping" not in runtime_source_ids
    assert "upwork_web_scraping" in archived_source_ids
    assert inventory_source_ids == runtime_source_ids | archived_source_ids


def test_inventory_classifies_requested_statuses_platforms_and_collectors() -> None:
    records = _build_source_inventory_records(load_config())
    by_id = {item["source_id"]: item for item in records}

    assert by_id["reddit_forhire_hiring_rss"]["inventory_status"] == "active"
    assert by_id["reddit_forhire_hiring_rss"]["platform_group"] == "reddit"
    assert by_id["reddit_forhire_hiring_rss"]["collector_group"] == "rss"

    assert by_id["hn_who_is_hiring"]["platform_group"] == "hn"
    assert by_id["hn_who_is_hiring"]["collector_group"] == "hn_algolia"

    assert by_id["weworkremotely_programming_rss"]["platform_group"] == "remote_board"
    assert by_id["weworkremotely_programming_rss"]["collector_group"] == "rss"

    assert by_id["github_bounty_issues"]["platform_group"] == "github"
    assert by_id["github_bounty_issues"]["collector_group"] == "github_search"

    assert by_id["algora_bounties"]["inventory_status"] == "manual_later"
    assert by_id["algora_bounties"]["platform_group"] == "bounty"
    assert by_id["opire_bounties"]["platform_group"] == "bounty"

    assert by_id["dework"]["inventory_status"] == "manual_later"
    assert by_id["dework"]["platform_group"] == "web3"
    assert by_id["dework"]["collector_group"] == "manual_later"

    assert by_id["upwork_web_scraping"]["inventory_status"] == "archived"
    assert by_id["upwork_web_scraping"]["platform_group"] == "marketplace_archived"


def test_marketplace_telegram_aggregators_remain_active() -> None:
    records = _build_source_inventory_records(load_config())
    by_id = {item["source_id"]: item for item in records}

    for source_id in (
        "tg_freelanceroff",
        "tg_upwork_webdev",
        "tg_react_upwork",
        "tg_freelancehunt_projects",
        "tg_freelance_dev_work",
    ):
        assert by_id[source_id]["inventory_status"] == "active"
        assert by_id[source_id]["platform_group"] == "telegram"
        assert by_id[source_id]["collector_group"] == "telegram"


def test_direct_web_login_wall_marketplaces_are_manual_later_while_telegram_feeds_stay_active() -> None:
    records = _build_source_inventory_records(load_config())
    by_id = {item["source_id"]: item for item in records}

    for source_id in (
        "freelancehunt_web",
        "laborx_freelance",
        "kwork_projects",
        "twine_jobs",
    ):
        assert by_id[source_id]["enabled"] is False
        assert by_id[source_id]["inventory_status"] == "manual_later"

    for source_id in (
        "tg_freelancehunt_projects",
        "tg_laborx",
        "tg_laborx_web3_jobs",
        "tg_laborx_web_feed",
    ):
        assert by_id[source_id]["enabled"] is True
        assert by_id[source_id]["inventory_status"] == "active"
        assert by_id[source_id]["platform_group"] == "telegram"


def test_upwork_telegram_api_is_archived_and_not_in_runtime_scan_set() -> None:
    config = load_config()
    runtime_source_ids = {source.id for source in config["sources"]["all"]}
    archived_source_ids = {source.id for source in config["sources"]["archived"]}
    records = _build_source_inventory_records(config)
    by_id = {item["source_id"]: item for item in records}

    assert "upwork_telegram_api" not in runtime_source_ids
    assert "upwork_telegram_api" in archived_source_ids
    assert by_id["upwork_telegram_api"]["inventory_status"] == "archived"
    assert by_id["upwork_telegram_api"]["platform_group"] == "marketplace_archived"
    assert by_id["upwork_telegram_api"]["contactability"] == "platform_only"


def test_manual_or_later_sources_are_disabled_for_mvp_scan() -> None:
    records = _build_source_inventory_records(load_config())
    by_id = {item["source_id"]: item for item in records}

    for source_id in ("contra", "braintrust", "malt", "yuno_juno"):
        assert by_id[source_id]["enabled"] is False
        assert by_id[source_id]["inventory_status"] == "manual_later"
        assert by_id[source_id]["collector_group"] == "manual_later"
        assert by_id[source_id]["actionability"] == "low"


def test_sources_command_supports_summary_filters(capsys) -> None:
    exit_code = main(["sources", "--summary", "--platform", "reddit"])
    output = capsys.readouterr().out

    assert exit_code == 0
    assert "Inventory scope:" in output
    assert "Applied filters: status=*, platform=reddit, actionability=*" in output
    assert "Matching sources:" not in output


def test_inventory_filter_by_status_platform_and_actionability() -> None:
    records = _build_source_inventory_records(load_config())

    filtered = _filter_source_inventory_records(
        records,
        status="test_later",
        platform="github",
        actionability="medium",
    )

    assert filtered
    assert {item["source_id"] for item in filtered} >= {
        "github_help_wanted_paid",
        "github_automation_bounty_issues",
    }
    assert all(item["inventory_status"] == "test_later" for item in filtered)
    assert all(item["platform_group"] == "github" for item in filtered)
    assert all(item["actionability"] == "medium" for item in filtered)
