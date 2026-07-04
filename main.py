import argparse
import hashlib
import re
from collections import Counter
from datetime import datetime, timedelta, timezone
from typing import Any, Iterable, Optional
from urllib import parse

from config import load_config
from collectors import collect_sources, get_proxy_diagnostics, get_telegram_diagnostics
from db import (
    cleanup_database,
    create_scan_run,
    finalize_scan_run,
    find_existing_lead,
    get_latest_scan_run,
    init_db,
    mark_leads_sent,
    reset_runtime_data,
    save_lead,
)
from models import Lead, RadarSource
from scoring import score_lead, would_send_lead
from telegram_bot import get_bot_diagnostics, send_digest


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="RadarBot CLI")
    subparsers = parser.add_subparsers(dest="command")
    sources_parser = subparsers.add_parser("sources", help="Validate and summarize configured radar sources.")
    sources_parser.add_argument("--summary", action="store_true", help="Show aggregate inventory counts only.")
    sources_parser.add_argument("--status", default="", help="Filter by derived status, for example test_later.")
    sources_parser.add_argument("--platform", default="", help="Filter by derived platform group.")
    sources_parser.add_argument("--actionability", default="", help="Filter by actionability level.")
    subparsers.add_parser("telegram-check", help="Validate Telethon session/account/proxy setup.")
    subparsers.add_parser("bot-check", help="Validate Telegram Bot API token/chat settings.")
    subparsers.add_parser("proxy-check", help="Validate web proxy loading and outbound IP behavior.")
    source_check_parser = subparsers.add_parser("source-check", help="Collect and diagnose one source only.")
    source_check_parser.add_argument("source_id", help="Configured source id to check.")
    browser_check_parser = subparsers.add_parser(
        "browser-check",
        help="Open one source in Camoufox headless mode and print render diagnostics.",
    )
    browser_check_parser.add_argument("source_id", help="Configured source id to check.")
    browser_check_parser.add_argument(
        "--proxy-mode",
        default="",
        help="Browser proxy mode override: none/direct, http, socks5, socks5_auth, bridge, or env/current.",
    )
    browser_check_parser.add_argument(
        "--no-proxy",
        action="store_true",
        help="Shortcut for --proxy-mode none.",
    )
    browser_open_check_parser = subparsers.add_parser(
        "browser-open-check",
        help="Open one source in Camoufox once and print a short public-content diagnostic report.",
    )
    browser_open_check_parser.add_argument("source_id", help="Configured source id to check.")
    browser_open_check_parser.add_argument(
        "--proxy-mode",
        default="",
        help="Browser proxy mode override: none/direct, http, socks5, socks5_auth, bridge, or env/current.",
    )
    browser_open_check_parser.add_argument(
        "--no-proxy",
        action="store_true",
        help="Shortcut for --proxy-mode none.",
    )
    browser_open_check_parser.add_argument(
        "--entry-homepage-first",
        action="store_true",
        help="Open source homepage first and stop if it shows challenge/captcha/login wall.",
    )
    browser_open_check_parser.add_argument(
        "--persistent-profile",
        default="",
        help="Persistent Camoufox profile directory for this diagnostic.",
    )
    browser_open_check_parser.add_argument(
        "--headful",
        action="store_true",
        help="Run Camoufox headful for this diagnostic.",
    )
    browser_open_check_parser.add_argument(
        "--geoip",
        action="store_true",
        help="Enable Camoufox geoip-based locale/timezone alignment.",
    )
    browser_open_check_parser.add_argument(
        "--locale",
        default="",
        help="Locale override, or auto to keep Camoufox geoip-driven/default locale.",
    )
    browser_open_check_parser.add_argument(
        "--timezone",
        default="",
        help="Timezone override, or auto to keep Camoufox geoip-driven/default timezone.",
    )
    browser_open_check_parser.add_argument(
        "--bridge-proxy",
        default="",
        help="HTTP bridge proxy override, for example http://127.0.0.1:18080.",
    )
    browser_proxy_check_parser = subparsers.add_parser(
        "browser-proxy-check",
        help="Open a safe test URL in Camoufox and print transport/proxy diagnostics.",
    )
    browser_proxy_check_parser.add_argument(
        "--proxy-mode",
        default="",
        help="Browser proxy mode override: none/direct, http, socks5, socks5_auth, bridge, or env/current.",
    )
    browser_proxy_check_parser.add_argument(
        "--test-url",
        default="https://example.com",
        help="Safe test URL to open in the browser.",
    )
    browser_proxy_check_parser.add_argument(
        "--no-proxy",
        action="store_true",
        help="Shortcut for --proxy-mode none.",
    )
    subparsers.add_parser("status", help="Show the latest scan summary and recent source errors.")
    test_score_parser = subparsers.add_parser("test-score", help="Score a lead-like text sample.")
    test_score_parser.add_argument("text", help="Lead text to score.")
    cleanup_parser = subparsers.add_parser("cleanup", help="Delete expired leads and old scan history.")
    cleanup_parser.add_argument("--dry-run", action="store_true", help="Show what would be deleted.")
    cleanup_parser.add_argument("--vacuum", action="store_true", help="Run VACUUM after cleanup.")
    reset_parser = subparsers.add_parser(
        "reset-db-data",
        help="Delete runtime scan data while preserving the SQLite schema and indexes.",
    )
    reset_parser.add_argument("--no-vacuum", action="store_true", help="Skip VACUUM after reset.")
    scan_parser = subparsers.add_parser("scan", help="Run the lead collection pipeline.")
    scan_parser.add_argument("--dry-run", action="store_true", help="Collect, score, and save without sending.")
    scan_parser.add_argument("--send", action="store_true", help="Send the digest after a successful scan.")
    scan_parser.add_argument("--backfill", action="store_true", help="Use backfill lookback settings.")
    return parser


def _format_parser_line(label: str, file_config: dict) -> str:
    section_summary = ", ".join(
        f"{section}={count}" for section, count in file_config["section_counts"].items()
    )
    return (
        f"- {label}: {file_config['total_sources']} sources, "
        f"status={file_config['status']}, "
        f"enabled={file_config['enabled_count']}, "
        f"disabled={file_config['disabled_count']}, "
        f"sections[{section_summary}]"
    )


INVENTORY_PLATFORM_ORDER = (
    "telegram",
    "reddit",
    "hn",
    "remote_board",
    "github",
    "bounty",
    "web3",
    "marketplace_archived",
)
INVENTORY_COLLECTOR_ORDER = (
    "telegram",
    "rss",
    "api",
    "github_search",
    "hn_algolia",
    "manual_later",
)
REMOTE_BOARD_PLATFORMS = {"remoteok", "jobicy", "weworkremotely", "remotive", "himalayas"}
BOUNTY_PLATFORMS = {"algora", "opire"}
WEB3_SOURCE_IDS = {"dework", "gitcoin_bounties", "onlydust"}


def _derive_inventory_status(source: RadarSource) -> str:
    raw_status = str(
        source.raw_config.get("source_status") or source.raw_config.get("status") or ""
    ).strip().lower()

    if bool(source.raw_config.get("archived")) or "archived" in raw_status:
        return "archived"
    if raw_status == "manual_later":
        return "manual_later"
    if raw_status == "test_later":
        return "test_later"
    if source.enabled:
        return "active"
    return "disabled"


def _derive_platform_group(source: RadarSource) -> str:
    catalog_label = str(source.raw_config.get("_catalog_label", "")).strip().lower()
    if catalog_label == "marketplace_archived":
        return "marketplace_archived"

    if source.source_kind in {"telegram_channels", "telegram_web_feeds"}:
        return "telegram"

    platform = str(source.raw_config.get("platform", "")).strip().lower()
    parser_type = source.parser_type.strip().lower()
    tags = {str(tag).strip().lower() for tag in source.tags}

    if platform == "reddit" or parser_type == "reddit_rss":
        return "reddit"
    if platform == "hn" or parser_type == "hn_algolia":
        return "hn"
    if platform in REMOTE_BOARD_PLATFORMS:
        return "remote_board"
    if platform == "github":
        return "github"
    if platform in BOUNTY_PLATFORMS or parser_type in {"algora_bounty", "opire_bounty"}:
        return "bounty"
    if "web3" in tags or platform == "laborx" or source.id in WEB3_SOURCE_IDS:
        return "web3"
    return platform or "other"


def _derive_collector_group(source: RadarSource, inventory_status: str) -> str:
    if source.source_kind in {"telegram_channels", "telegram_web_feeds"}:
        return "telegram"

    source_type = source.source_type.strip().lower()
    parser_type = source.parser_type.strip().lower()

    if source_type == "rss" or parser_type in {"reddit_rss", "generic_job_rss"}:
        return "rss"
    if source_type in {"api", "jobicy_api", "himalayas_api"} or parser_type in {
        "remoteok_api",
        "jobicy_api",
        "himalayas_api",
    }:
        return "api"
    if source_type == "github_search" or parser_type == "github_issue":
        return "github_search"
    if source_type == "hn_algolia" or parser_type == "hn_algolia":
        return "hn_algolia"
    if inventory_status == "manual_later" or source.source_kind == "manual_or_later_sources":
        return "manual_later"
    return source_type or parser_type or source.source_kind or "other"


def _build_source_inventory_records(config: dict) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    for source in config["sources"]["inventory"]:
        inventory_status = _derive_inventory_status(source)
        records.append(
            {
                "source_id": source.id,
                "title": source.display_title,
                "enabled": bool(source.enabled),
                "priority": source.priority,
                "platform_group": _derive_platform_group(source),
                "collector_group": _derive_collector_group(source, inventory_status),
                "inventory_status": inventory_status,
                "actionability": str(source.raw_config.get("actionability", "")).strip().lower() or "unknown",
                "min_score": source.min_score,
                "source_kind": source.source_kind,
                "catalog_label": str(source.raw_config.get("_catalog_label", "")).strip().lower(),
                "contactability": str(source.raw_config.get("contactability", "")).strip().lower(),
                "require_contact_signal_for_digest": bool(
                    source.raw_config.get("require_contact_signal_for_digest", False)
                ),
                "require_contract_or_freelance_signal": bool(
                    source.raw_config.get("require_contract_or_freelance_signal", False)
                ),
                "raw_status": str(
                    source.raw_config.get("source_status") or source.raw_config.get("status") or ""
                ).strip().lower(),
            }
        )
    return sorted(records, key=lambda item: item["source_id"])


def _filter_source_inventory_records(
    records: list[dict[str, Any]],
    *,
    status: str,
    platform: str,
    actionability: str,
) -> list[dict[str, Any]]:
    normalized_status = status.strip().lower()
    normalized_platform = platform.strip().lower()
    normalized_actionability = actionability.strip().lower()

    filtered = records
    if normalized_status:
        filtered = [item for item in filtered if item["inventory_status"] == normalized_status]
    if normalized_platform:
        filtered = [item for item in filtered if item["platform_group"] == normalized_platform]
    if normalized_actionability:
        filtered = [item for item in filtered if item["actionability"] == normalized_actionability]
    return filtered


def _print_counter_section(title: str, counter: Counter[str], ordered_labels: tuple[str, ...]) -> None:
    print(f"{title}:")
    for label in ordered_labels:
        print(f"  {label}: {counter.get(label, 0)}")
    other_count = sum(count for label, count in counter.items() if label not in ordered_labels)
    if other_count:
        print(f"  other: {other_count}")


def run_sources_command(args: argparse.Namespace) -> int:
    config = load_config()
    source_catalog = config["source_catalog"]
    high = source_catalog["high"]
    low = source_catalog["low"]
    archived = source_catalog["archived"]
    records = _build_source_inventory_records(config)
    filtered_records = _filter_source_inventory_records(
        records,
        status=args.status,
        platform=args.platform,
        actionability=args.actionability,
    )
    status_counts = Counter(item["inventory_status"] for item in filtered_records)
    platform_counts = Counter(item["platform_group"] for item in filtered_records)
    collector_counts = Counter(item["collector_group"] for item in filtered_records)
    enabled_count = sum(1 for item in filtered_records if item["enabled"])
    disabled_count = len(filtered_records) - enabled_count

    print(
        f"Inventory scope: {len(filtered_records)} matching sources"
        f" of {source_catalog['inventory_total_count']} total"
    )
    print(f"High priority sources: {high['total_sources']}")
    print(f"Low priority sources: {low['total_sources']}")
    print(f"Archived marketplace sources: {archived['total_sources']}")
    print(f"Enabled sources: {enabled_count}")
    print(f"Disabled sources: {disabled_count}")
    print(f"Active sources: {status_counts.get('active', 0)}")
    print(f"Test later sources: {status_counts.get('test_later', 0)}")
    print(f"Manual later sources: {status_counts.get('manual_later', 0)}")
    print(f"Archived sources: {status_counts.get('archived', 0)}")
    if args.status or args.platform or args.actionability:
        print(
            "Applied filters: "
            f"status={args.status or '*'}, platform={args.platform or '*'}, actionability={args.actionability or '*'}"
        )
    print("Parser summary:")
    print(_format_parser_line("high", high))
    print(_format_parser_line("low", low))
    print(_format_parser_line("marketplace_archived", archived))
    _print_counter_section("Platform groups", platform_counts, INVENTORY_PLATFORM_ORDER)
    _print_counter_section("Collector groups", collector_counts, INVENTORY_COLLECTOR_ORDER)

    if not args.summary:
        print("Matching sources:")
        if not filtered_records:
            print("  none")
        else:
            for item in filtered_records:
                min_score = (
                    str(int(item["min_score"])) if isinstance(item["min_score"], float) and item["min_score"].is_integer()
                    else str(item["min_score"])
                    if item["min_score"] is not None
                    else "-"
                )
                print(
                    "  "
                    f"{item['source_id']} | status={item['inventory_status']} | enabled={'yes' if item['enabled'] else 'no'}"
                    f" | platform={item['platform_group']} | collector={item['collector_group']}"
                    f" | actionability={item['actionability']} | min_score={min_score}"
                )
    return 0


def _format_check_path(path: str, exists: bool) -> str:
    return f"{'ok' if exists else 'missing'} ({path or 'not set'})"


def run_telegram_check_command() -> int:
    config = load_config()
    diagnostics = get_telegram_diagnostics(config)

    if diagnostics["proxy_requested"]:
        if diagnostics["proxy_configured"]:
            proxy_summary = (
                f"configured (type={diagnostics['proxy_type']}, "
                f"auth={'yes' if diagnostics['proxy_has_auth'] else 'no'})"
            )
        else:
            proxy_summary = "incomplete"
    else:
        proxy_summary = "not configured"

    if diagnostics["authorized"] is None:
        authorized = "unknown"
    else:
        authorized = "yes" if diagnostics["authorized"] else "no"

    print(f"Use Telethon: {'yes' if diagnostics['use_telethon'] else 'no'}")
    print(f"Public fallback: {'yes' if diagnostics['public_fallback'] else 'no'}")
    print(f"Session file: {_format_check_path(diagnostics['session_path'], diagnostics['session_exists'])}")
    print(
        "Account JSON: "
        + _format_check_path(diagnostics["account_json_path"], diagnostics["account_json_exists"])
    )
    print(f"API credentials loaded: {'yes' if diagnostics['credentials_loaded'] else 'no'}")
    print(f"Proxy: {proxy_summary}")
    print(f"Telethon package: {'available' if diagnostics['telethon_available'] else 'missing'}")
    print(
        "Basic Telegram connection: "
        + ("ok" if diagnostics["basic_connection_ok"] else "not verified")
    )
    print(f"Authorized: {authorized}")
    if diagnostics["error_code"]:
        print(f"Diagnostic code: {diagnostics['error_code']}")
    print(f"Result: {diagnostics['result']}")
    return 0 if diagnostics["result"] in {"ready", "fallback_only"} else 1


def run_bot_check_command() -> int:
    config = load_config()
    diagnostics = get_bot_diagnostics(config)

    print(f"Bot token present: {'yes' if diagnostics['token_present'] else 'no'}")
    print(f"Chat ID present: {'yes' if diagnostics['chat_id_present'] else 'no'}")
    print(f"Bot API getMe: {'ok' if diagnostics['bot_api_ok'] else 'failed'}")
    print(f"Test send: {'ok' if diagnostics['test_send_ok'] else 'failed'}")
    if diagnostics["bot_username"]:
        print(f"Bot username: @{diagnostics['bot_username']}")
    if diagnostics["error_code"]:
        print(f"Diagnostic code: {diagnostics['error_code']}")
    print(f"Result: {diagnostics['result']}")
    return 0 if diagnostics["result"] == "ready" else 1


def _mask_text(value: str) -> str:
    text = str(value or "")
    if not text:
        return ""
    if len(text) <= 4:
        return "*" * len(text)
    return f"{text[:2]}***{text[-2:]}"


def run_proxy_check_command() -> int:
    config = load_config()
    proxy = dict(config.get("web", {}).get("proxy", {}))
    diagnostics = get_proxy_diagnostics(config)

    print("PROXY_* fields:")
    print(f"PROXY_HOST: {proxy.get('host') or 'not set'}")
    print(f"PROXY_PORT: {proxy.get('port') or 'not set'}")
    print(f"PROXY_USERNAME: {proxy.get('username') or 'not set'}")
    print(f"PROXY_PASSWORD: {_mask_text(str(proxy.get('password') or '')) or 'not set'}")
    print("HTTP(S)_PROXY:")
    print(f"HTTP_PROXY: {diagnostics['http_proxy_loaded'] or 'not set'}")
    print(f"HTTPS_PROXY: {diagnostics['https_proxy_loaded'] or 'not set'}")
    print(f"Proxy enabled: {'yes' if diagnostics['proxy_enabled'] else 'no'}")
    print(f"Proxy source: {diagnostics['proxy_source']}")
    print(f"Proxy URL: {diagnostics['proxy_url_masked'] or 'not set'}")
    print(
        "Requests client uses proxy: "
        + (
            f"yes ({diagnostics['outbound_ip_proxy']})"
            if diagnostics["requests_uses_proxy"]
            else f"no ({diagnostics['requests_proxy'].get('error') or 'not configured'})"
        )
    )
    print(
        "HTTPX client uses proxy: "
        + (
            f"yes ({diagnostics['httpx_proxy'].get('ip') or 'unknown'})"
            if diagnostics["httpx_uses_proxy"]
            else f"no ({diagnostics['httpx_proxy'].get('error') or 'not configured'})"
        )
    )
    print(f"Outbound IP without proxy: {diagnostics['outbound_ip_direct'] or 'unknown'}")
    print(f"Outbound IP via proxy: {diagnostics['outbound_ip_proxy'] or 'unknown'}")
    return 0 if diagnostics["requests_uses_proxy"] or not diagnostics["proxy_enabled"] else 1


def run_status_command() -> int:
    config = load_config()
    init_db(config["db_path"])
    latest = get_latest_scan_run(config["db_path"])

    if latest is None:
        print("No scan runs recorded yet.")
        return 0

    print(f"Last scan ID: {latest['id']}")
    print(f"Started: {latest['started_at']}")
    print(f"Finished: {latest['finished_at'] or 'running'}")
    print(f"Status: {latest['status']}")
    print(
        f"Sources: total={latest['sources_total']}, checked={latest['sources_checked']}, "
        f"failed={latest['sources_failed']}"
    )
    print(
        f"Leads: seen={latest['leads_seen']}, new={latest['leads_new']}, "
        f"duplicate={latest['leads_duplicate']}, rejected={latest['leads_rejected']}, "
        f"sent={latest['leads_sent']}"
    )

    source_stats = [
        item for item in latest.get("source_stats", [])
        if isinstance(item, dict)
    ]
    date_diagnostics = _aggregate_date_diagnostics(source_stats)
    print(
        "Date window: "
        f"oldest={date_diagnostics['oldest_published_at'] or 'none'}, "
        f"newest={date_diagnostics['newest_published_at'] or 'none'}"
    )
    print(
        "Date filtering: "
        f"skipped_old={date_diagnostics['skipped_old_count']}, "
        f"missing_date={date_diagnostics['missing_date_count']}"
    )
    if source_stats:
        print("Top sources:")
        top_sources = sorted(
            source_stats,
            key=lambda item: (
                int(item.get("items_found", 0) or 0),
                int(item.get("items_new", 0) or 0),
                str(item.get("source_id", "")),
            ),
            reverse=True,
        )[:5]
        for item in top_sources:
            print(
                f"- {item.get('source_id', 'unknown')}: "
                f"found={item.get('items_found', 0)}, "
                f"new={item.get('items_new', 0)}, "
                f"sent={item.get('items_sent', 0)}, "
                f"status={item.get('status', 'unknown')}"
            )
    else:
        print("Top sources: none")

    errors = [item for item in latest.get("errors", []) if isinstance(item, dict)]
    if errors:
        print("Last errors:")
        for item in errors[:10]:
            source_id = item.get("source_id", "scan")
            print(f"- {source_id}: {item.get('error_code', 'unknown_error')}")
    else:
        print("Last errors: none")

    return 0


def run_source_check_command(source_id: str) -> int:
    config = load_config()
    source = next((item for item in config["sources"]["enabled"] if item.id == source_id), None)
    if source is None:
        print(f"Source not found or disabled: {source_id}")
        return 1

    collection = collect_sources([source], config)
    report = collection["reports"][0] if collection["reports"] else {}

    print(f"Source ID: {source.id}")
    print(f"Title: {source.display_title}")
    print(f"Type: {source.parser_type or source.source_type}")
    print(f"Priority: {source.priority}")
    print(f"URL: {source.url}")
    parts = parse.urlsplit(source.url)
    print("Method: GET")
    print(f"Path: {parts.path or '/'}")
    print(f"Query params: {parse.parse_qsl(parts.query, keep_blank_values=True)}")
    print(f"Lookback hours: {source.raw_config.get('lookback_hours')}")
    print(f"Max items per run: {source.raw_config.get('max_items_per_run')}")
    print(f"Source params: {source.raw_config}")
    print(f"Timeout seconds: {report.get('timeout_seconds')}")
    print(f"Retry attempts: {report.get('retry_attempts')}")
    print(f"Request delay range: {report.get('request_delay_range')}")
    print(f"Reddit source delay seconds: {report.get('reddit_source_delay_seconds')}")
    print(f"Proxy enabled: {'yes' if report.get('proxy_enabled') else 'no'}")
    print(f"Proxy source: {report.get('proxy_source') or 'none'}")
    print(f"Request User-Agent: {report.get('request_user_agent') or 'none'}")
    print(f"Request headers: {report.get('request_headers') or {}}")
    print(f"Status: {report.get('status', 'unknown')}")
    print(f"Error code: {report.get('error_code') or 'none'}")
    print(f"Allow curl_cffi fallback: {'yes' if report.get('allow_curl_cffi_fallback') else 'no'}")
    print(f"Fallback used: {'yes' if report.get('fallback_used') else 'no'}")
    print(f"Fallback reason: {report.get('fallback_reason') or 'none'}")
    print(f"Requests status code: {report.get('requests_status_code')}")
    print(f"Curl_cffi status code: {report.get('curl_cffi_status_code')}")
    print(f"Curl_cffi error type: {report.get('curl_cffi_error_type') or 'none'}")
    print(f"Transport used: {report.get('transport_used') or 'none'}")
    print(f"Error type: {report.get('error_type') or 'none'}")
    print(f"Recommendation: {report.get('recommendation') or 'none'}")
    print(f"Warmup enabled: {'yes' if report.get('use_warmup') else 'no'}")
    print(f"Warmup ok: {'yes' if report.get('warmup_ok') else 'no'}")
    print(f"Cookies received: {'yes' if report.get('cookies_received') else 'no'}")
    print(f"Request started at: {report.get('request_started_at') or 'none'}")
    print(f"Request elapsed ms: {report.get('request_elapsed_ms')}")
    print(f"Response content-type: {report.get('response_content_type') or 'none'}")
    print(f"Skipped due to cooldown: {'yes' if report.get('skipped_due_to_cooldown') else 'no'}")
    print(f"Cooldown until: {report.get('cooldown_until') or 'none'}")
    print(f"Consecutive rate limits: {report.get('consecutive_rate_limited', 0)}")
    print(f"If-None-Match sent: {'yes' if report.get('if_none_match_sent') else 'no'}")
    print(f"If-Modified-Since sent: {'yes' if report.get('if_modified_since_sent') else 'no'}")
    print(f"Not modified: {'yes' if report.get('not_modified') else 'no'}")
    print(f"Items found: {report.get('items_found', 0)}")
    print(f"Collected leads: {len(collection['leads'])}")
    return 0 if report.get("status") == "ok" else 1


def _resolve_browser_proxy_mode(proxy_mode: str, *, no_proxy: bool) -> str:
    return "none" if no_proxy else (proxy_mode or "")


def _print_browser_transport_diagnostics(diagnostics: dict[str, object]) -> None:
    print(f"Camoufox available: {'yes' if diagnostics.get('camoufox_available') else 'no'}")
    print(f"Camoufox binary ok: {'yes' if diagnostics.get('camoufox_binary_ok') else 'no'}")
    print(f"Browser proxy supported: {'true' if diagnostics.get('browser_proxy_supported') else 'unknown'}")
    print(f"Proxy mode: {diagnostics.get('proxy_mode') or 'none'}")
    print(f"Proxy enabled: {'yes' if diagnostics.get('proxy_enabled') else 'no'}")
    print(f"Proxy type: {diagnostics.get('proxy_type') or 'none'}")
    print(f"Proxy auth used: {'yes' if diagnostics.get('proxy_auth_used') else 'no'}")
    print(f"Proxy source: {diagnostics.get('proxy_source') or 'none'}")
    print(f"Proxy server masked: {diagnostics.get('proxy_server_masked') or 'not set'}")
    print(f"Current proxy mode: {diagnostics.get('current_proxy_mode') or 'none'}")
    print(f"Current proxy usable: {'true' if diagnostics.get('current_proxy_usable') else 'false'}")
    print(f"Browser started: {'yes' if diagnostics.get('browser_started') else 'no'}")
    print(f"Test URL: {diagnostics.get('test_url') or diagnostics.get('url') or 'none'}")
    print(f"Final URL: {diagnostics.get('final_url') or 'none'}")
    print(f"Title: {diagnostics.get('title') or 'none'}")
    print(
        "Status code: "
        + (
            str(diagnostics.get("status_code"))
            if diagnostics.get("status_code") is not None
            else "unknown"
        )
    )
    print(f"Visible text length: {diagnostics.get('visible_text_length', 0)}")
    print(f"Outbound IP: {diagnostics.get('outbound_ip') or 'unknown'}")
    print(f"Error type: {diagnostics.get('error_type') or 'none'}")
    print(f"Failure reason: {diagnostics.get('failure_reason') or 'none'}")
    print(f"Error message sanitized: {diagnostics.get('error_message_sanitized') or 'none'}")
    print(f"Recommendation: {diagnostics.get('recommendation') or 'none'}")


def run_browser_check_command(source_id: str, *, proxy_mode: str = "", no_proxy: bool = False) -> int:
    from browser_checks import run_browser_check

    config = load_config()
    source = next((item for item in config["sources"]["enabled"] if item.id == source_id), None)
    if source is None:
        print(f"Source not found or disabled: {source_id}")
        return 1

    diagnostics = run_browser_check(
        source,
        config,
        proxy_mode=_resolve_browser_proxy_mode(proxy_mode, no_proxy=no_proxy),
    )

    print(f"Source ID: {diagnostics['source_id']}")
    print(f"URL: {diagnostics['url']}")
    _print_browser_transport_diagnostics(diagnostics)
    print(f"HTML length: {diagnostics['html_length']}")
    print(f"Cards count: {diagnostics['cards_count']}")
    print(f"Blocked detected: {'yes' if diagnostics['blocked_detected'] else 'no'}")
    print(f"Login required detected: {'yes' if diagnostics['login_required_detected'] else 'no'}")
    print(f"Captcha detected: {'yes' if diagnostics['captcha_detected'] else 'no'}")
    print(
        "Cloudflare/challenge detected: "
        + ("yes" if diagnostics["cloudflare_or_challenge_detected"] else "no")
    )
    print(f"Recommendation: {diagnostics['recommendation']}")
    return 0 if diagnostics["browser_started"] else 1


def _format_tri_state(value: object) -> str:
    if value is True:
        return "true"
    if value is False:
        return "false"
    return "unknown"


def _safe_console_text(value: object) -> str:
    text = str(value or "")
    try:
        text.encode("cp1252")
        return text
    except UnicodeEncodeError:
        return text.encode("cp1252", errors="replace").decode("cp1252")


def run_browser_open_check_command(
    source_id: str,
    *,
    proxy_mode: str = "",
    no_proxy: bool = False,
    entry_homepage_first: bool = False,
    persistent_profile: str = "",
    headful: bool = False,
    geoip: bool = False,
    locale: str = "",
    timezone: str = "",
    bridge_proxy: str = "",
) -> int:
    from browser_checks import run_browser_open_check

    config = load_config()
    source = next((item for item in config["sources"]["all"] if item.id == source_id), None)
    if source is None:
        print(f"Source not found: {source_id}")
        return 1

    diagnostics = run_browser_open_check(
        source,
        config,
        proxy_mode=_resolve_browser_proxy_mode(proxy_mode, no_proxy=no_proxy),
        launch_options={
            "entry_homepage_first": entry_homepage_first,
            "persistent_profile": persistent_profile,
            "headful": headful,
            "geoip": geoip,
            "locale": "" if locale == "auto" else locale,
            "timezone": "" if timezone == "auto" else timezone,
            "proxy_server_override": bridge_proxy,
            "debug_dir": "diagnostics" if entry_homepage_first and source.id.startswith("upwork_") else "",
        },
    )

    print(f"source_id: {diagnostics['source_id']}")
    print(f"url: {diagnostics['url']}")
    if diagnostics.get("proxy_exit_ip") is not None:
        print(f"proxy_exit_ip: {_safe_console_text(diagnostics.get('proxy_exit_ip') or 'unknown')}")
    if diagnostics.get("detected_country") is not None:
        print(f"detected_country: {_safe_console_text(diagnostics.get('detected_country') or 'unknown')}")
    if diagnostics.get("detected_timezone") is not None:
        print(f"detected_timezone: {_safe_console_text(diagnostics.get('detected_timezone') or 'unknown')}")
    if diagnostics.get("detected_locale") is not None:
        print(f"detected_locale: {_safe_console_text(diagnostics.get('detected_locale') or 'unknown')}")
    if diagnostics.get("homepage_result") is not None:
        print(f"homepage_result: {_safe_console_text(diagnostics.get('homepage_result') or 'unknown')}")
    if diagnostics.get("target_result") is not None:
        print(f"target_result: {_safe_console_text(diagnostics.get('target_result') or 'unknown')}")
    print(f"final_url: {_safe_console_text(diagnostics.get('final_url') or 'none')}")
    print(f"page_title: {_safe_console_text(diagnostics.get('page_title') or 'none')}")
    print(f"transport_ok: {_format_tri_state(diagnostics.get('transport_ok'))}")
    print(f"html_length: {diagnostics.get('html_length', 0)}")
    print(f"text_length: {diagnostics.get('text_length', 0)}")
    print(f"visible_order_cards: {_format_tri_state(diagnostics.get('visible_order_cards'))}")
    print(f"login_required: {_format_tri_state(diagnostics.get('login_required'))}")
    print(f"captcha_or_challenge: {_format_tri_state(diagnostics.get('captcha_or_challenge'))}")
    print(f"empty_js_shell: {_format_tri_state(diagnostics.get('empty_js_shell'))}")
    print(f"useful_public_content: {_format_tri_state(diagnostics.get('useful_public_content'))}")
    print(f"recommendation: {_safe_console_text(diagnostics.get('recommendation') or 'none')}")
    print(f"short_reason: {_safe_console_text(diagnostics.get('short_reason') or 'none')}")
    if diagnostics.get("final_recommendation") is not None:
        print(f"final_recommendation: {_safe_console_text(diagnostics.get('final_recommendation') or 'none')}")
    return 0 if diagnostics.get("transport_ok") else 1


def run_browser_proxy_check_command(*, test_url: str, proxy_mode: str = "", no_proxy: bool = False) -> int:
    from browser_checks import run_browser_proxy_check

    config = load_config()
    diagnostics = run_browser_proxy_check(
        config,
        test_url=test_url,
        proxy_mode=_resolve_browser_proxy_mode(proxy_mode, no_proxy=no_proxy),
    )
    _print_browser_transport_diagnostics(diagnostics)
    return 0 if diagnostics.get("browser_started") else 1


def _build_sample_source(priority: str) -> RadarSource:
    return RadarSource(
        id=f"sample_{priority}",
        source_kind="manual",
        source_type="manual",
        parser_type="manual",
        title=f"Sample {priority} source",
        priority=priority,
        enabled=True,
    )


def _format_size_bytes(value: int) -> str:
    units = ("B", "KB", "MB", "GB", "TB")
    size = float(max(0, int(value)))
    for unit in units:
        if size < 1024 or unit == units[-1]:
            if unit == "B":
                return f"{int(size)} {unit}"
            return f"{size:.1f} {unit}"
        size /= 1024
    return f"{size:.1f} TB"


def _print_cleanup_summary(summary: dict, *, label: str = "Cleanup") -> None:
    deleted_by_rule = summary.get("deleted_by_rule", {})
    deleted_parts = [
        f"{rule}={count}"
        for rule, count in deleted_by_rule.items()
        if int(count or 0) > 0
    ]
    deleted_line = ", ".join(deleted_parts) if deleted_parts else "none"
    action_word = "would delete" if summary.get("dry_run") else "deleted"

    print(f"{label}:")
    print(f"Leads before: {summary['leads_before']}")
    print(f"Leads {action_word}: {summary['leads_deleted']}")
    print(f"Deleted by rule: {deleted_line}")
    print(f"Remaining leads: {summary['leads_remaining']}")
    print(f"Scan runs {action_word}: {summary['scan_runs_deleted']}")
    print(
        "DB size: "
        f"{_format_size_bytes(summary['db_size_before'])} -> "
        f"{_format_size_bytes(summary['db_size_after'])}"
    )
    print(f"Vacuum applied: {'yes' if summary.get('vacuum_applied') else 'no'}")


def run_cleanup_command(*, dry_run: bool = False, vacuum: bool = False) -> int:
    config = load_config()
    init_db(config["db_path"])
    summary = cleanup_database(
        config["cleanup"],
        db_path=config["db_path"],
        dry_run=dry_run,
        vacuum=(vacuum or bool(config["cleanup"].get("vacuum", False))),
    )
    _print_cleanup_summary(summary)
    return 0


def run_reset_db_data_command(*, vacuum: bool = True) -> int:
    config = load_config()
    init_db(config["db_path"])
    summary = reset_runtime_data(
        db_path=config["db_path"],
        vacuum=vacuum,
    )

    print("DB reset summary:")
    print(f"DB path: {summary['db_path']}")
    print(f"Cleared tables: {', '.join(summary['cleared_tables']) if summary['cleared_tables'] else 'none'}")
    for table_name in ("leads", "scan_runs", "lead_events", "source_errors", "seen_hashes"):
        before = summary["table_counts_before"].get(table_name)
        after = summary["table_counts_after"].get(table_name)
        if before is None and after is None:
            print(f"- {table_name}: not present")
        else:
            print(f"- {table_name}: {before} -> {after}")
    print(
        "DB size: "
        f"{_format_size_bytes(summary['db_size_before'])} -> "
        f"{_format_size_bytes(summary['db_size_after'])}"
    )
    print(f"Indexes preserved: {'yes' if summary['indexes_preserved'] else 'no'}")
    print(f"Schema preserved: {'yes' if summary['schema_preserved'] else 'no'}")
    print(f"SQLite sequence reset: {'yes' if summary['sqlite_sequence_reset'] else 'no'}")
    print(f"Vacuum applied: {'yes' if summary['vacuum_applied'] else 'no'}")
    return 0


def _normalize_hash_text(value: str) -> str:
    return re.sub(r"\s+", " ", (value or "").casefold()).strip()


def _normalize_url_for_hash(value: str) -> str:
    raw_value = (value or "").strip()
    if not raw_value:
        return ""

    parts = parse.urlsplit(raw_value)
    query_pairs = parse.parse_qsl(parts.query, keep_blank_values=True)
    normalized_query = parse.urlencode(sorted(query_pairs))
    normalized_path = parts.path.rstrip("/")
    return parse.urlunsplit(
        (
            parts.scheme.lower(),
            parts.netloc.lower(),
            normalized_path,
            normalized_query,
            "",
        )
    )


def _hash_value(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest() if value else ""


def _prepare_lead_hashes(lead: Lead) -> Lead:
    lead.url_hash = _hash_value(_normalize_url_for_hash(lead.url))
    lead.text_hash = _hash_value(_normalize_hash_text(f"{lead.title} {lead.text}"))
    return lead


def _mark_duplicate_lead(lead: Lead, duplicate_of: Optional[Lead]) -> Lead:
    lead.status = "duplicate"
    lead.score = 0
    lead.matched_keywords = []
    lead.risk_flags = []
    duplicate_label = f"#{duplicate_of.id}" if duplicate_of is not None and duplicate_of.id is not None else "existing lead"
    lead.reasons = [f"duplicate of {duplicate_label}"]
    lead.raw_payload = {
        **lead.raw_payload,
        "duplicate_of": duplicate_of.id if duplicate_of is not None else None,
    }
    return lead


def _select_digest_leads(leads: list[Lead], config: dict) -> list[Lead]:
    total_limit = int(config.get("digest_total_limit", 25) or 25)
    high_limit = int(config.get("digest_high_per_source_limit", 8) or 8)
    low_limit = int(config.get("digest_low_per_source_limit", 5) or 5)
    selected: list[Lead] = []
    per_source_counts: dict[str, int] = {}

    def _sort_key(lead: Lead) -> tuple[float, str, str]:
        published = lead.published_at.isoformat() if lead.published_at is not None else ""
        return (lead.score, published, lead.id and str(lead.id) or "")

    for lead in sorted(leads, key=_sort_key, reverse=True):
        source_key = lead.source_id or "_unknown"
        priority = (lead.source_priority or "").strip().lower()
        per_source_limit = high_limit if priority == "high" else low_limit
        if per_source_counts.get(source_key, 0) >= per_source_limit:
            continue

        selected.append(lead)
        per_source_counts[source_key] = per_source_counts.get(source_key, 0) + 1
        if len(selected) >= total_limit:
            break

    return selected


def _can_send_saved_lead(lead: Lead, source: Optional[RadarSource], config: dict) -> bool:
    if lead.id is None:
        return False
    if lead.sent_at is not None or lead.status == "sent":
        return False
    lookback_hours = int(config.get("scan_lookback_hours", config.get("default_lookback_hours", 24)) or 24)
    if lead.published_at is None:
        return False
    if not _is_within_lookback(lead, now_utc=datetime.now(timezone.utc), lookback_hours=lookback_hours):
        return False
    return would_send_lead(lead, source, config)


def _build_scan_config(base_config: dict, *, backfill: bool) -> dict:
    scan_config = dict(base_config)
    if backfill:
        scan_config["digest_total_limit"] = int(base_config.get("backfill_digest_total_limit", 50) or 50)
        scan_config["digest_high_per_source_limit"] = int(
            base_config.get("backfill_digest_high_per_source_limit", 15) or 15
        )
        scan_config["digest_low_per_source_limit"] = int(
            base_config.get("backfill_digest_low_per_source_limit", 8) or 8
        )
        scan_config["scan_lookback_hours"] = int(base_config.get("backfill_lookback_hours", 48) or 48)
    else:
        scan_config["scan_lookback_hours"] = int(base_config.get("default_lookback_hours", 24) or 24)
    return scan_config


def _coerce_utc_datetime(value: object) -> Optional[datetime]:
    if value in (None, ""):
        return None
    if isinstance(value, datetime):
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)
    text = str(value).strip()
    if not text:
        return None
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _is_within_lookback(lead: Lead, *, now_utc: datetime, lookback_hours: int) -> bool:
    if lead.published_at is None:
        return True

    published = lead.published_at
    if published.tzinfo is None:
        published = published.replace(tzinfo=timezone.utc)
    else:
        published = published.astimezone(timezone.utc)
    return published >= now_utc - timedelta(hours=lookback_hours)


def _aggregate_date_diagnostics(source_stats: list[dict]) -> dict[str, object]:
    oldest: Optional[datetime] = None
    newest: Optional[datetime] = None
    skipped_old_count = 0
    missing_date_count = 0

    for item in source_stats:
        skipped_old_count += int(item.get("skipped_old_count", 0) or 0)
        missing_date_count += int(item.get("missing_date_count", 0) or 0)

        oldest_value = _coerce_utc_datetime(item.get("oldest_published_at"))
        newest_value = _coerce_utc_datetime(item.get("newest_published_at"))
        if oldest_value is not None and (oldest is None or oldest_value < oldest):
            oldest = oldest_value
        if newest_value is not None and (newest is None or newest_value > newest):
            newest = newest_value

    return {
        "oldest_published_at": oldest.isoformat() if oldest is not None else "",
        "newest_published_at": newest.isoformat() if newest is not None else "",
        "skipped_old_count": skipped_old_count,
        "missing_date_count": missing_date_count,
    }


def run_scan_command(*, dry_run: bool, send: bool, backfill: bool) -> int:
    if dry_run and send:
        print("Choose either scan --dry-run or scan --send.")
        return 1
    if not dry_run and not send:
        print("Use scan --dry-run, scan --send, scan --backfill, or scan --backfill --send.")
        return 1

    config = load_config()
    scan_config = _build_scan_config(config, backfill=backfill)
    init_db(scan_config["db_path"])

    enabled_sources = list(scan_config["sources"]["enabled"])
    source_map = {source.id: source for source in enabled_sources}
    run_id = create_scan_run(
        status="running",
        sources_total=len(enabled_sources),
        db_path=scan_config["db_path"],
    )

    collection = {"leads": [], "reports": [], "errors": [], "warnings": []}
    report_map: dict[str, dict] = {}
    leads_new = 0
    leads_duplicate = 0
    leads_rejected = 0
    leads_sent = 0
    send_error_code = ""
    sendable_leads_by_key: dict[str, Lead] = {}
    exit_code = 0
    cleanup_summary: Optional[dict] = None
    saved_leads = 0
    now_utc = datetime.now(timezone.utc)
    lookback_hours = int(scan_config.get("scan_lookback_hours", 24) or 24)

    try:
        collection = collect_sources(enabled_sources, scan_config)
        report_map = {
            str(report.get("source_id", "")): {
                **report,
                "items_new": 0,
                "items_duplicate": 0,
                "items_rejected": 0,
                "items_sent": 0,
                "items_skipped_old": int(report.get("items_skipped_old", 0) or 0),
                "items_missing_date": int(report.get("items_missing_date", 0) or 0),
            }
            for report in collection["reports"]
        }

        for lead in collection["leads"]:
            source = source_map.get(lead.source_id)
            source_report = report_map.setdefault(
                lead.source_id,
                {
                    "source_id": lead.source_id,
                    "parser_type": lead.source_type,
                    "status": "ok",
                    "items_found": 0,
                    "error_code": "",
                    "items_new": 0,
                    "items_duplicate": 0,
                    "items_rejected": 0,
                    "items_sent": 0,
                    "items_skipped_old": 0,
                    "items_missing_date": 0,
                },
            )
            if not _is_within_lookback(lead, now_utc=now_utc, lookback_hours=lookback_hours):
                source_report["items_skipped_old"] += 1
                source_report["skipped_old_count"] = int(source_report.get("skipped_old_count", 0) or 0) + 1
                continue
            if lead.published_at is None:
                source_report["items_missing_date"] += 1
                source_report["missing_date_count"] = int(source_report.get("missing_date_count", 0) or 0) + 1
            _prepare_lead_hashes(lead)
            duplicate_of = find_existing_lead(
                url_hash=lead.url_hash,
                text_hash=lead.text_hash,
                db_path=scan_config["db_path"],
            )

            if duplicate_of is not None:
                _mark_duplicate_lead(lead, duplicate_of)
                leads_duplicate += 1
                source_report["items_duplicate"] += 1
                if send and _can_send_saved_lead(duplicate_of, source_map.get(duplicate_of.source_id), scan_config):
                    sendable_leads_by_key[str(duplicate_of.id)] = duplicate_of
            else:
                score_lead(lead, source, scan_config)
                leads_new += 1
                source_report["items_new"] += 1
                if lead.published_at is None:
                    lead.status = "skipped"
                    lead.reasons = list(dict.fromkeys([*lead.reasons, "missing_published_at"]))
                if lead.status == "rejected":
                    leads_rejected += 1
                    source_report["items_rejected"] += 1
                if would_send_lead(lead, source, scan_config):
                    candidate_key = f"new:{lead.url_hash or lead.text_hash or id(lead)}"
                    sendable_leads_by_key[candidate_key] = lead

            save_lead(lead, db_path=scan_config["db_path"])
            saved_leads += 1

        digest_candidates = len(sendable_leads_by_key)

        if send and sendable_leads_by_key:
            bot_diagnostics = get_bot_diagnostics(scan_config)
            if bot_diagnostics["result"] != "ready":
                send_error_code = f"bot_not_ready:{bot_diagnostics.get('error_code') or 'unknown'}"
                exit_code = 1
                digest_leads = []
            else:
                digest_leads = _select_digest_leads(list(sendable_leads_by_key.values()), scan_config)
                send_digest(digest_leads, scan_config)
                leads_sent = mark_leads_sent(digest_leads, db_path=scan_config["db_path"])
                for lead in digest_leads:
                    if lead.source_id in report_map:
                        report_map[lead.source_id]["items_sent"] += 1
        else:
            if send and not sendable_leads_by_key:
                digest_leads = []
            else:
                digest_leads = []

        source_stats = list(report_map.values())
        finalize_scan_run(
            run_id,
            status=(
                "completed_with_errors"
                if collection["errors"] or send_error_code
                else "completed"
            ),
            sources_checked=len(collection["reports"]),
            sources_failed=len(collection["errors"]),
            leads_seen=len(collection["leads"]),
            leads_new=leads_new,
            leads_duplicate=leads_duplicate,
            leads_rejected=leads_rejected,
            leads_sent=leads_sent,
            source_stats=source_stats,
            errors=(
                [*collection["errors"], {"error_code": send_error_code}]
                if send_error_code
                else collection["errors"]
            ),
            db_path=scan_config["db_path"],
        )
    except Exception as exc:
        if send and not send_error_code:
            send_error_code = f"send_failed:{exc.__class__.__name__}"
        finalize_scan_run(
            run_id,
            status="failed",
            sources_checked=len(collection["reports"]),
            sources_failed=len(collection["errors"]),
            leads_seen=len(collection["leads"]),
            leads_new=leads_new,
            leads_duplicate=leads_duplicate,
            leads_rejected=leads_rejected,
            leads_sent=leads_sent,
            source_stats=list(report_map.values()),
            errors=[
                *collection["errors"],
                {"error_code": send_error_code or f"scan_failed:{exc.__class__.__name__}"},
            ],
            db_path=scan_config["db_path"],
        )
        raise

    if scan_config.get("cleanup", {}).get("auto_after_scan", True):
        try:
            cleanup_summary = cleanup_database(
                scan_config["cleanup"],
                db_path=scan_config["db_path"],
                dry_run=False,
                vacuum=bool(scan_config["cleanup"].get("vacuum", False)),
            )
        except Exception as exc:
            print(f"Auto cleanup error: cleanup_failed:{exc.__class__.__name__}")
            if exit_code == 0:
                exit_code = 1

    scan_mode = "backfill-send" if backfill and send else (
        "backfill-dry-run" if backfill else ("send" if send else "dry-run")
    )
    print(f"Scan mode: {scan_mode}")
    print(f"Lookback hours: {lookback_hours}")
    print(
        f"Sources: total={len(enabled_sources)}, checked={len(collection['reports'])}, "
        f"failed={len(collection['errors'])}, warnings={len(collection.get('warnings', []))}"
    )
    print(
        f"Leads: seen={len(collection['leads'])}, new={leads_new}, "
        f"duplicate={leads_duplicate}, rejected={leads_rejected}"
    )
    date_diagnostics = _aggregate_date_diagnostics(list(report_map.values()))
    print(
        "Date window: "
        f"oldest={date_diagnostics['oldest_published_at'] or 'none'}, "
        f"newest={date_diagnostics['newest_published_at'] or 'none'}"
    )
    print(
        "Date filtering: "
        f"skipped_old={date_diagnostics['skipped_old_count']}, "
        f"missing_date={date_diagnostics['missing_date_count']}"
    )
    print(f"Digest candidates: {digest_candidates}")
    if send:
        print(f"Digest sent: {leads_sent}")
        if send_error_code:
            print(f"Digest error: {send_error_code}")
    print(f"Saved leads: {saved_leads}")
    if collection["errors"]:
        print("Source errors:")
        for error_payload in collection["errors"]:
            print(
                f"- {error_payload['source_id']}: "
                f"{error_payload['error_code']}"
            )
    if collection.get("warnings"):
        print("Source warnings:")
        for warning_payload in collection["warnings"]:
            line = f"- {warning_payload['source_id']}: {warning_payload['error_code']}"
            cooldown_until = str(warning_payload.get("cooldown_until", "") or "").strip()
            if cooldown_until:
                line += f" (cooldown_until={cooldown_until})"
            print(line)
    else:
        print("Source errors: none")
    if cleanup_summary is not None:
        _print_cleanup_summary(cleanup_summary, label="Auto cleanup")
    return exit_code


def run_test_score_command(text: str) -> int:
    config = load_config()
    high_source = _build_sample_source("high")
    low_source = _build_sample_source("low")

    scored_high = score_lead(
        Lead(title=text, text=text, raw_payload={"input_text": text}),
        high_source,
        config,
    )
    scored_low = score_lead(
        Lead(title=text, text=text, raw_payload={"input_text": text}),
        low_source,
        config,
    )
    would_send_high = would_send_lead(scored_high, high_source, config)
    would_send_low = would_send_lead(scored_low, low_source, config)

    print(f"Score: {scored_high.score}")
    print(
        "Matched keywords: "
        + (", ".join(scored_high.matched_keywords) if scored_high.matched_keywords else "none")
    )
    print("Reasons:")
    if scored_high.reasons:
        for reason in scored_high.reasons:
            print(f"- {reason}")
    else:
        print("- none")

    print(
        "Risk flags: " + (", ".join(scored_high.risk_flags) if scored_high.risk_flags else "none")
    )
    print(
        "Contact signals: "
        + (", ".join(scored_high.contact_signals) if scored_high.contact_signals else "none")
    )
    print(f"Contactability: {scored_high.contactability or 'unknown'}")
    print(f"Actionability bonus: {scored_high.actionability_bonus}")
    print(
        "Actionability reasons: "
        + (
            ", ".join(scored_high.actionability_reasons)
            if scored_high.actionability_reasons
            else "none"
        )
    )
    budget_analysis = (
        scored_high.raw_payload.get("budget_analysis", {})
        if isinstance(scored_high.raw_payload, dict)
        else {}
    )
    print(
        "Budget USD estimate: "
        + (
            f"{scored_high.budget_usd_estimate:.2f}"
            if scored_high.budget_usd_estimate is not None
            else "none"
        )
    )
    print(
        "Budget confidence: "
        + (str(budget_analysis.get("confidence", "")).strip() or "none")
    )
    print(
        "Budget flags: "
        + (
            ", ".join(budget_analysis.get("flags", []))
            if isinstance(budget_analysis.get("flags"), list) and budget_analysis.get("flags")
            else "none"
        )
    )
    print(f"Status: {scored_high.status}")
    print(f"would_send_for_high_priority: {'yes' if would_send_high else 'no'}")
    print(f"would_send_for_low_priority: {'yes' if would_send_low else 'no'}")
    return 0


def main(argv: Optional[Iterable[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)

    if args.command == "sources":
        return run_sources_command(args)
    if args.command == "telegram-check":
        return run_telegram_check_command()
    if args.command == "bot-check":
        return run_bot_check_command()
    if args.command == "proxy-check":
        return run_proxy_check_command()
    if args.command == "source-check":
        return run_source_check_command(args.source_id)
    if args.command == "browser-check":
        return run_browser_check_command(
            args.source_id,
            proxy_mode=args.proxy_mode,
            no_proxy=bool(args.no_proxy),
        )
    if args.command == "browser-open-check":
        return run_browser_open_check_command(
            args.source_id,
            proxy_mode=args.proxy_mode,
            no_proxy=bool(args.no_proxy),
            entry_homepage_first=bool(args.entry_homepage_first),
            persistent_profile=args.persistent_profile,
            headful=bool(args.headful),
            geoip=bool(args.geoip),
            locale=args.locale,
            timezone=args.timezone,
            bridge_proxy=args.bridge_proxy,
        )
    if args.command == "browser-proxy-check":
        return run_browser_proxy_check_command(
            test_url=args.test_url,
            proxy_mode=args.proxy_mode,
            no_proxy=bool(args.no_proxy),
        )
    if args.command == "status":
        return run_status_command()
    if args.command == "test-score":
        return run_test_score_command(args.text)
    if args.command == "cleanup":
        return run_cleanup_command(dry_run=args.dry_run, vacuum=args.vacuum)
    if args.command == "reset-db-data":
        return run_reset_db_data_command(vacuum=not args.no_vacuum)
    if args.command == "scan":
        return run_scan_command(dry_run=args.dry_run, send=args.send, backfill=args.backfill)

    parser.print_help()
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
