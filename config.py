import os
import re
from pathlib import Path
from typing import Any, Dict, List, Mapping, Tuple
from urllib.parse import quote, urlparse

import yaml
from dotenv import load_dotenv
from models import RadarSource

BASE_DIR = Path(__file__).resolve().parent
ENV_PATH = BASE_DIR / ".env"
HIGH_PRIORITY_SOURCES_PATH = BASE_DIR / "config" / "radar_sources_high_priority.yaml"
LOW_PRIORITY_SOURCES_PATH = BASE_DIR / "config" / "radar_sources_low_priority.yaml"
ARCHIVED_MARKETPLACE_SOURCES_PATH = (
    BASE_DIR / "config" / "archive" / "radar_sources_disabled_marketplaces.yaml"
)
SCORING_PATH = BASE_DIR / "config" / "scoring.yaml"
DB_PATH = BASE_DIR / "data" / "radar.sqlite3"
SESSION_DIR = BASE_DIR / "sessions"
LEGACY_SESSION_DIR = BASE_DIR / "session"
_TRUE_VALUES = {"1", "true", "yes", "on"}
_DEFAULT_BROWSER_PROFILES = [
    {
        "id": "chrome_windows",
        "user_agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/137.0.0.0 Safari/537.36"
        ),
        "accept_language": "en-US,en;q=0.9",
    },
    {
        "id": "edge_windows",
        "user_agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/137.0.0.0 Safari/537.36 Edg/137.0.3296.52"
        ),
        "accept_language": "en-US,en;q=0.8",
    },
    {
        "id": "firefox_windows",
        "user_agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:139.0) "
            "Gecko/20100101 Firefox/139.0"
        ),
        "accept_language": "en-US,en;q=0.7",
    },
]


def _get_env_int(name: str, default: int) -> int:
    value = os.getenv(name, "").strip()
    if not value:
        return default
    try:
        return int(value)
    except ValueError:
        return default


def _get_env_bool(name: str, default: bool) -> bool:
    value = os.getenv(name)
    if value is None:
        return default

    normalized = value.strip().lower()
    if not normalized:
        return default
    return normalized in _TRUE_VALUES


def _mask_secret(value: str) -> str:
    text = str(value or "")
    if not text:
        return ""
    if len(text) <= 4:
        return "*" * len(text)
    return f"{text[:2]}***{text[-2:]}"


def _mask_proxy_url(value: str) -> str:
    proxy_url = str(value or "").strip()
    if not proxy_url:
        return ""

    parsed = urlparse(proxy_url)
    if not parsed.scheme or not parsed.hostname:
        return proxy_url

    auth = ""
    if parsed.username:
        auth = quote(parsed.username, safe="")
        if parsed.password:
            auth = f"{auth}:{quote(_mask_secret(parsed.password), safe='')}"
        auth = f"{auth}@"

    netloc = f"{auth}{parsed.hostname}"
    if parsed.port:
        netloc = f"{netloc}:{parsed.port}"
    return parsed._replace(netloc=netloc).geturl()


def _normalize_proxy_scheme(proxy_type: str) -> str:
    normalized = (proxy_type or "").strip().lower() or "socks5"
    if normalized == "socks5":
        return "socks5h"
    return normalized


def _build_proxy_url(
    scheme: str,
    host: str,
    port: str,
    username: str,
    password: str,
) -> str:
    normalized_scheme = _normalize_proxy_scheme(scheme)
    auth = ""
    if username or password:
        auth = quote(username or "", safe="")
        if password:
            auth = f"{auth}:{quote(password, safe='')}"
        auth = f"{auth}@"
    return f"{normalized_scheme}://{auth}{host}:{port}"


def normalize_telegram_handle(value: str) -> str:
    raw_value = (value or "").strip().rstrip("/")
    if not raw_value:
        return ""

    if "t.me/" in raw_value:
        raw_value = raw_value.split("t.me/", 1)[1]

    raw_value = raw_value.lstrip("@/")
    if raw_value.startswith("s/"):
        raw_value = raw_value[2:]

    username = raw_value.split("/", 1)[0].split("?", 1)[0].strip()
    return f"@{username}" if username else ""


def _resolve_runtime_path(raw_value: str, patterns: tuple[str, ...]) -> dict[str, Any]:
    configured = (raw_value or "").strip()
    candidates: list[Path] = []

    if configured:
        configured_path = Path(configured)
        candidates.append(configured_path if configured_path.is_absolute() else BASE_DIR / configured_path)
    else:
        for search_dir in (SESSION_DIR, LEGACY_SESSION_DIR):
            if not search_dir.exists():
                continue
            for pattern in patterns:
                candidates.extend(sorted(search_dir.glob(pattern)))

    resolved = candidates[0] if candidates else None
    exists = bool(resolved and resolved.exists())
    return {
        "configured": configured,
        "resolved_path": str(resolved) if resolved is not None else "",
        "exists": exists,
        "autodetected": not configured and exists,
    }


def _find_nested_value(payload: Any, keys: tuple[str, ...]) -> Any:
    if isinstance(payload, dict):
        for key in keys:
            value = payload.get(key)
            if value not in (None, ""):
                return value
        for value in payload.values():
            nested = _find_nested_value(value, keys)
            if nested not in (None, ""):
                return nested

    if isinstance(payload, list):
        for item in payload:
            nested = _find_nested_value(item, keys)
            if nested not in (None, ""):
                return nested

    return None


def _load_telegram_account_settings(account_path: str) -> dict[str, Any]:
    resolved = _resolve_runtime_path(account_path, ("*.json",))
    result = {
        **resolved,
        "loaded": False,
        "api_id": None,
        "api_hash": "",
        "credentials_loaded": False,
        "error": "",
    }

    if not resolved["exists"]:
        return result

    try:
        with Path(resolved["resolved_path"]).open("r", encoding="utf-8") as handle:
            payload = yaml.safe_load(handle)
    except (OSError, yaml.YAMLError) as exc:
        result["error"] = f"account_json_unreadable:{exc.__class__.__name__}"
        return result

    if not isinstance(payload, (dict, list)):
        result["error"] = "account_json_invalid:unsupported_shape"
        return result

    api_id_raw = _find_nested_value(payload, ("api_id", "app_id", "telegram_api_id"))
    api_hash_raw = _find_nested_value(payload, ("api_hash", "app_hash", "telegram_api_hash"))

    try:
        api_id = int(api_id_raw) if api_id_raw not in (None, "") else None
    except (TypeError, ValueError):
        api_id = None

    api_hash = str(api_hash_raw or "").strip()
    result["loaded"] = True
    result["api_id"] = api_id
    result["api_hash"] = api_hash
    result["credentials_loaded"] = api_id is not None and bool(api_hash)
    if not result["credentials_loaded"]:
        result["error"] = "account_json_missing_credentials"
    return result


def _load_proxy_settings() -> dict[str, Any]:
    proxy_host = os.getenv("PROXY_HOST", "").strip()
    proxy_port_raw = os.getenv("PROXY_PORT", "").strip()
    proxy_username = os.getenv("PROXY_USERNAME", "").strip()
    proxy_password = os.getenv("PROXY_PASSWORD", "").strip()
    proxy_type = os.getenv("PROXY_TYPE", "socks5").strip().lower()
    http_proxy = os.getenv("HTTP_PROXY", "").strip()
    https_proxy = os.getenv("HTTPS_PROXY", "").strip()
    proxy_url = https_proxy or http_proxy
    proxy_source = "none"

    if https_proxy:
        proxy_source = "HTTPS_PROXY"
    elif http_proxy:
        proxy_source = "HTTP_PROXY"
    elif proxy_host and proxy_port_raw:
        proxy_source = "PROXY_FIELDS"
        proxy_url = _build_proxy_url(
            proxy_type or "socks5h",
            proxy_host,
            proxy_port_raw,
            proxy_username,
            proxy_password,
        )

    if proxy_url:
        parsed = urlparse(proxy_url)
        proxy_host = proxy_host or (parsed.hostname or "")
        proxy_port_raw = proxy_port_raw or (str(parsed.port) if parsed.port else "")
        proxy_username = proxy_username or (parsed.username or "")
        proxy_password = proxy_password or (parsed.password or "")
        if parsed.scheme:
            proxy_type = parsed.scheme.lower().replace("h", "")

    use_proxy = _get_env_bool("USE_PROXY", bool(proxy_url or (proxy_host and proxy_port_raw)))

    proxy_port = None
    if proxy_port_raw:
        try:
            proxy_port = int(proxy_port_raw)
        except ValueError:
            proxy_port = None

    enabled = use_proxy and bool(proxy_host and proxy_port and proxy_url)

    return {
        "requested": use_proxy,
        "enabled": enabled,
        "type": proxy_type,
        "scheme": _normalize_proxy_scheme(proxy_type),
        "host": proxy_host,
        "port": proxy_port,
        "username": proxy_username,
        "password": proxy_password,
        "has_auth": bool(proxy_username or proxy_password),
        "http_proxy": http_proxy,
        "https_proxy": https_proxy,
        "http_proxy_masked": _mask_proxy_url(http_proxy),
        "https_proxy_masked": _mask_proxy_url(https_proxy),
        "proxy_url": proxy_url,
        "proxy_url_masked": _mask_proxy_url(proxy_url),
        "source": proxy_source,
        "requests_proxies": {"http": proxy_url, "https": proxy_url} if enabled else {},
    }


def _normalize_browser_proxy_mode(value: str) -> str:
    normalized = str(value or "").strip().lower()
    if normalized in {"", "none", "no-proxy", "no_proxy", "direct"}:
        return "none"
    if normalized in {"env", "http", "bridge"}:
        return normalized
    return "none"


def _load_browser_proxy_settings(web_proxy_settings: Mapping[str, Any]) -> dict[str, Any]:
    mode = _normalize_browser_proxy_mode(os.getenv("BROWSER_PROXY_MODE", "none"))
    enabled_flag = _get_env_bool("BROWSER_PROXY_ENABLED", mode != "none")
    browser_proxy_server = os.getenv("BROWSER_PROXY_SERVER", "").strip()
    browser_proxy_username = os.getenv("BROWSER_PROXY_USERNAME", "").strip()
    browser_proxy_password = os.getenv("BROWSER_PROXY_PASSWORD", "").strip()
    browser_proxy_bypass = os.getenv("BROWSER_PROXY_BYPASS", "").strip()
    browser_http_proxy = os.getenv("BROWSER_HTTP_PROXY", "").strip() or os.getenv("HTTP_PROXY_BROWSER", "").strip()

    proxy_url = ""
    source = "none"
    error = ""

    if mode == "env":
        proxy_url = str(web_proxy_settings.get("proxy_url", "") or "")
        source = str(web_proxy_settings.get("source", "none") or "none")
        if not proxy_url:
            error = "browser_env_proxy_not_configured"
    elif mode == "http":
        if browser_http_proxy:
            proxy_url = browser_http_proxy
            source = "BROWSER_HTTP_PROXY" if os.getenv("BROWSER_HTTP_PROXY", "").strip() else "HTTP_PROXY_BROWSER"
        elif browser_proxy_server.lower().startswith("http://") or browser_proxy_server.lower().startswith("https://"):
            proxy_url = _build_proxy_url(
                browser_proxy_server.split("://", 1)[0],
                urlparse(browser_proxy_server).hostname or "",
                str(urlparse(browser_proxy_server).port or ""),
                browser_proxy_username,
                browser_proxy_password,
            ) if urlparse(browser_proxy_server).hostname and urlparse(browser_proxy_server).port else browser_proxy_server
            source = "BROWSER_PROXY_SERVER"
        else:
            error = "browser_http_proxy_not_configured"
    elif mode == "bridge":
        if browser_proxy_server:
            parsed = urlparse(browser_proxy_server)
            if parsed.scheme and parsed.hostname and parsed.port:
                proxy_url = _build_proxy_url(
                    parsed.scheme,
                    parsed.hostname,
                    str(parsed.port),
                    browser_proxy_username or (parsed.username or ""),
                    browser_proxy_password or (parsed.password or ""),
                )
            else:
                proxy_url = browser_proxy_server
            source = "BROWSER_PROXY_SERVER"
        else:
            error = "browser_proxy_server_not_configured"

    if mode == "none":
        enabled_flag = False

    parsed = urlparse(proxy_url) if proxy_url else None
    proxy_type = ""
    host = ""
    port = None
    username = ""
    password = ""
    if parsed is not None:
        proxy_type = parsed.scheme.lower()
        host = parsed.hostname or ""
        port = parsed.port
        username = browser_proxy_username or (parsed.username or "")
        password = browser_proxy_password or (parsed.password or "")

    enabled = bool(enabled_flag and proxy_url and host and port)
    if mode in {"http", "bridge"} and not proxy_url:
        enabled = False
    if mode == "env":
        enabled = bool(enabled_flag and web_proxy_settings.get("enabled") and proxy_url)

    return {
        "mode": mode,
        "requested": enabled_flag,
        "enabled": enabled,
        "source": source,
        "proxy_url": proxy_url,
        "proxy_url_masked": _mask_proxy_url(proxy_url),
        "type": proxy_type,
        "host": host,
        "port": port,
        "username": username,
        "password": password,
        "has_auth": bool(username or password),
        "bypass": browser_proxy_bypass,
        "error": error,
    }


def _repair_yaml_indentation(text: str) -> Tuple[str, bool]:
    repaired_lines: List[str] = []
    changed = False

    for line in text.splitlines():
        match = re.match(r"^( +)-(\s+.*)$", line)
        if match:
            indent = len(match.group(1))
            if indent % 2 == 1:
                repaired_lines.append(f"{' ' * (indent - 1)}-{match.group(2)}")
                changed = True
                continue

        repaired_lines.append(line)

    suffix = "\n" if text.endswith("\n") else ""
    return "\n".join(repaired_lines) + suffix, changed


def _load_yaml_file(path: Path) -> Dict[str, Any]:
    with path.open("r", encoding="utf-8") as handle:
        text = handle.read()

    errors: List[str] = []
    attempts = [("loaded", text)]
    repaired_text, repaired = _repair_yaml_indentation(text)
    if repaired:
        attempts.append(("repaired", repaired_text))

    for status, candidate in attempts:
        try:
            data = yaml.safe_load(candidate) or {}
            if not isinstance(data, dict):
                raise ValueError(f"{path.name} must contain a top-level mapping")
            return {
                "data": data,
                "status": status,
                "repair_applied": status == "repaired",
                "errors": errors,
            }
        except (yaml.YAMLError, ValueError) as exc:
            errors.append(f"{status}: {exc}")

    raise ValueError(f"Unable to parse {path.name}: {' | '.join(errors)}")


def _normalize_source_item(section: str, priority_label: str, item: Dict[str, Any]) -> Dict[str, Any]:
    normalized = dict(item)
    normalized["enabled"] = bool(normalized.get("enabled", True))
    normalized["priority"] = str(normalized.get("priority") or priority_label)
    normalized["source_kind"] = section
    normalized["_catalog_label"] = priority_label

    handle = normalize_telegram_handle(str(normalized.get("handle", "")))
    if handle:
        normalized["handle"] = handle
        normalized["telegram_username"] = handle.lstrip("@")

        if section == "telegram_channels":
            normalized.setdefault("url", f"https://t.me/{normalized['telegram_username']}")
            normalized.setdefault("public_url", f"https://t.me/s/{normalized['telegram_username']}")

    return normalized


def _normalize_sources_file(path: Path, priority_label: str) -> Dict[str, Any]:
    loaded = _load_yaml_file(path)
    source_data = loaded["data"]
    normalized_sections: Dict[str, List[Dict[str, Any]]] = {}
    section_counts: Dict[str, int] = {}
    enabled_count = 0
    disabled_count = 0

    for section, entries in source_data.items():
        if isinstance(entries, list):
            normalized_entries = [
                _normalize_source_item(section, priority_label, entry)
                for entry in entries
                if isinstance(entry, dict)
            ]
            normalized_sections[section] = normalized_entries
            section_counts[section] = len(normalized_entries)
            enabled_count += sum(1 for entry in normalized_entries if entry["enabled"])
            disabled_count += sum(1 for entry in normalized_entries if not entry["enabled"])
        else:
            normalized_sections[section] = entries

    return {
        "label": priority_label,
        "path": str(path),
        "status": loaded["status"],
        "repair_applied": loaded["repair_applied"],
        "errors": loaded["errors"],
        "sections": normalized_sections,
        "items": [
            RadarSource.from_dict(entry, source_kind=section)
            for section, entries in normalized_sections.items()
            if isinstance(entries, list)
            for entry in entries
        ],
        "section_counts": section_counts,
        "total_sources": sum(section_counts.values()),
        "enabled_count": enabled_count,
        "disabled_count": disabled_count,
    }


def _load_scoring() -> Dict[str, Any]:
    if not SCORING_PATH.exists():
        return {}

    with SCORING_PATH.open("r", encoding="utf-8") as handle:
        return yaml.safe_load(handle) or {}


def load_config() -> Dict[str, Any]:
    load_dotenv(ENV_PATH)

    high_priority_sources = _normalize_sources_file(HIGH_PRIORITY_SOURCES_PATH, "high")
    low_priority_sources = _normalize_sources_file(LOW_PRIORITY_SOURCES_PATH, "low")
    archived_marketplace_sources = _normalize_sources_file(
        ARCHIVED_MARKETPLACE_SOURCES_PATH,
        "marketplace_archived",
    )
    all_sources = [*high_priority_sources["items"], *low_priority_sources["items"]]
    enabled_sources = [source for source in all_sources if source.enabled]
    inventory_sources = [*all_sources, *archived_marketplace_sources["items"]]
    telegram_session = _resolve_runtime_path(os.getenv("TELEGRAM_SESSION_PATH", ""), ("*.session",))
    telegram_account = _load_telegram_account_settings(os.getenv("TELEGRAM_ACCOUNT_JSON", ""))
    proxy_settings = _load_proxy_settings()
    browser_proxy_settings = _load_browser_proxy_settings(proxy_settings)
    request_timeout_seconds = _get_env_int("REQUEST_TIMEOUT_SECONDS", 20)
    public_telegram_fallback = _get_env_bool("PUBLIC_TELEGRAM_FALLBACK", True)
    use_telethon = _get_env_bool("USE_TELETHON", True)
    db_path = os.getenv("DB_PATH", "").strip()
    resolved_db_path = str((BASE_DIR / db_path).resolve()) if db_path and not Path(db_path).is_absolute() else (
        db_path or str(DB_PATH)
    )

    return {
        "base_dir": str(BASE_DIR),
        "db_path": resolved_db_path,
        "session_dir": str(SESSION_DIR),
        "env_path": str(ENV_PATH),
        "sources_high_path": str(HIGH_PRIORITY_SOURCES_PATH),
        "sources_low_path": str(LOW_PRIORITY_SOURCES_PATH),
        "sources_archive_path": str(ARCHIVED_MARKETPLACE_SOURCES_PATH),
        "scoring_path": str(SCORING_PATH),
        "scoring": _load_scoring(),
        "telegram_bot_token": os.getenv("TELEGRAM_BOT_TOKEN", ""),
        "telegram_chat_id": os.getenv("TELEGRAM_CHAT_ID", ""),
        "log_level": os.getenv("LOG_LEVEL", "INFO"),
        "print_secrets": os.getenv("PRINT_SECRETS", "false"),
        "request_timeout_seconds": request_timeout_seconds,
        "web_retry_attempts": _get_env_int("WEB_RETRY_ATTEMPTS", 3),
        "max_items_per_source": _get_env_int("MAX_ITEMS_PER_SOURCE", 50),
        "default_lookback_hours": _get_env_int("DEFAULT_LOOKBACK_HOURS", 24),
        "backfill_lookback_hours": _get_env_int("BACKFILL_LOOKBACK_HOURS", 48),
        "public_telegram_fallback": public_telegram_fallback,
        "high_priority_min_score_default": _get_env_int("HIGH_PRIORITY_MIN_SCORE_DEFAULT", 65),
        "low_priority_min_score_default": _get_env_int("LOW_PRIORITY_MIN_SCORE_DEFAULT", 82),
        "digest_min_score": _get_env_int("DIGEST_MIN_SCORE", 70),
        "digest_total_limit": _get_env_int("DIGEST_TOTAL_LIMIT", 25),
        "digest_high_per_source_limit": _get_env_int("DIGEST_HIGH_PER_SOURCE_LIMIT", 8),
        "digest_low_per_source_limit": _get_env_int("DIGEST_LOW_PER_SOURCE_LIMIT", 5),
        "backfill_digest_total_limit": _get_env_int("BACKFILL_DIGEST_TOTAL_LIMIT", 50),
        "backfill_digest_high_per_source_limit": _get_env_int("BACKFILL_HIGH_PER_SOURCE_LIMIT", 15),
        "backfill_digest_low_per_source_limit": _get_env_int("BACKFILL_LOW_PER_SOURCE_LIMIT", 8),
        "cleanup": {
            "auto_after_scan": _get_env_bool("AUTO_CLEANUP_AFTER_SCAN", True),
            "vacuum": _get_env_bool("CLEANUP_VACUUM", False),
            "duplicate_days": _get_env_int("CLEANUP_DUPLICATE_DAYS", 7),
            "rejected_days": _get_env_int("CLEANUP_REJECTED_DAYS", 7),
            "skipped_days": _get_env_int("CLEANUP_SKIPPED_DAYS", 7),
            "low_budget_days": _get_env_int("CLEANUP_LOW_BUDGET_DAYS", 7),
            "low_score_days": _get_env_int("CLEANUP_LOW_SCORE_DAYS", 7),
            "mid_score_days": _get_env_int("CLEANUP_MID_SCORE_DAYS", 10),
            "high_score_days": _get_env_int("CLEANUP_HIGH_SCORE_DAYS", 20),
            "sent_days": _get_env_int("CLEANUP_SENT_DAYS", 30),
            "interesting_days": _get_env_int("CLEANUP_INTERESTING_DAYS", 45),
            "scan_run_days": _get_env_int("CLEANUP_SCAN_RUN_DAYS", 14),
            "errors_days": _get_env_int("CLEANUP_ERRORS_DAYS", 14),
            "keep_recent_days": _get_env_int("CLEANUP_KEEP_RECENT_DAYS", 3),
        },
        "telegram": {
            "use_telethon": use_telethon,
            "session_path": telegram_session["resolved_path"],
            "session_path_configured": telegram_session["configured"],
            "session_exists": telegram_session["exists"],
            "session_autodetected": telegram_session["autodetected"],
            "account_json_path": telegram_account["resolved_path"],
            "account_json_configured": telegram_account["configured"],
            "account_json_exists": telegram_account["exists"],
            "account_json_autodetected": telegram_account["autodetected"],
            "account_json_loaded": telegram_account["loaded"],
            "credentials_loaded": telegram_account["credentials_loaded"],
            "api_id": telegram_account["api_id"],
            "api_hash": telegram_account["api_hash"],
            "account_error": telegram_account["error"],
            "proxy": proxy_settings,
            "public_fallback": public_telegram_fallback,
            "history_limit": _get_env_int("TELEGRAM_HISTORY_LIMIT", 80),
            "request_timeout_seconds": request_timeout_seconds,
            "ready_for_telethon": (
                use_telethon
                and telegram_session["exists"]
                and telegram_account["credentials_loaded"]
            ),
        },
        "web": {
            "proxy": proxy_settings,
            "browser_proxy": browser_proxy_settings,
            "request_timeout_seconds": request_timeout_seconds,
            "retry_attempts": _get_env_int("WEB_RETRY_ATTEMPTS", 3),
            "reddit_user_agent": (
                os.getenv("REDDIT_USER_AGENT", "").strip()
                or "RadarBot/0.1 freelance-lead-monitor contact:local"
            ),
            "reddit_source_delay_seconds": _get_env_int("REDDIT_SOURCE_DELAY_SECONDS", 90),
            "browser_profiles": list(_DEFAULT_BROWSER_PROFILES),
            "default_use_warmup": True,
            "default_allow_curl_cffi_fallback": False,
            "default_request_delay_range": [1.5, 5.0],
            "debug_outbound_ip": str(os.getenv("LOG_LEVEL", "INFO")).strip().upper() == "DEBUG",
        },
        "sources": {
            "high": high_priority_sources["items"],
            "low": low_priority_sources["items"],
            "archived": archived_marketplace_sources["items"],
            "all": all_sources,
            "enabled": enabled_sources,
            "inventory": inventory_sources,
        },
        "source_catalog": {
            "high": high_priority_sources,
            "low": low_priority_sources,
            "archived": archived_marketplace_sources,
            "enabled_count": high_priority_sources["enabled_count"] + low_priority_sources["enabled_count"],
            "disabled_count": high_priority_sources["disabled_count"] + low_priority_sources["disabled_count"],
            "inventory_total_count": len(inventory_sources),
        },
    }
