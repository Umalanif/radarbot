from __future__ import annotations

import asyncio
import html
import json
import random
import re
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any, Iterable, Mapping
from urllib import parse

import httpx
import requests

from config import normalize_telegram_handle
from models import Lead, RadarSource

try:
    from curl_cffi import requests as curl_cffi_requests
except ImportError:
    curl_cffi_requests = None

try:
    import socks
except ImportError:
    socks = None

try:
    import brotli
except ImportError:
    try:
        import brotlicffi as brotli
    except ImportError:
        brotli = None

_PROXY_TYPES = {
    "socks5": getattr(socks, "SOCKS5", None),
    "socks4": getattr(socks, "SOCKS4", None),
    "http": getattr(socks, "HTTP", None),
}
_GENERIC_HTML_TYPES = {"generic_cards", "generic_html", "peopleperhour"}
_TELEGRAM_TYPES = {"telegram", "telegram_public"}
_API_TYPES = {"api", "hn_algolia", "himalayas_api", "jobicy_api", "remoteok_api"}
_RSS_TYPES = {"rss", "reddit_rss", "generic_job_rss"}
_ATOM_NS = "{http://www.w3.org/2005/Atom}"
_CONTENT_NS = "{http://purl.org/rss/1.0/modules/content/}"
_HTML_HREF_PATTERN = re.compile(r"""href=["'](?P<href>[^"']+)["']""", flags=re.IGNORECASE)
_HTML_BREAK_TAG_PATTERN = re.compile(r"(?i)<br\s*/?>")
_HTML_LIST_ITEM_OPEN_PATTERN = re.compile(r"(?i)<li\b[^>]*>")
_HTML_LIST_ITEM_CLOSE_PATTERN = re.compile(r"(?i)</li\s*>")
_HTML_BLOCK_TAG_PATTERN = re.compile(
    r"(?i)</?(?:div|p|h[1-6]|ul|ol|section|article|header|footer|table|tr)\b[^>]*>"
)
_HTML_TAG_PATTERN = re.compile(r"(?s)<[^>]+>")
_URL_PATTERN = re.compile(r"""https?://[^\s<>()"']+|(?:www\.)[^\s<>()"']+""", flags=re.IGNORECASE)
_SCRIPT_TAG_PATTERN = re.compile(r"(?is)<script\b[^>]*>(?P<body>.*?)</script>")
_EMAIL_PATTERN = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_TELEGRAM_PATTERN = re.compile(r"https?://t\.me/(?:s/)?[A-Za-z0-9_]+|(?<![\w@])@[A-Za-z0-9_]{4,}", re.IGNORECASE)
_DISCORD_PATTERN = re.compile(r"https?://(?:www\.)?(?:discord\.gg|discord(?:app)?\.com)/[^\s<>()\"']+", re.IGNORECASE)
_GITHUB_REPO_API_PATTERN = re.compile(r"https?://api\.github\.com/repos/(?P<owner>[^/]+)/(?P<repo>[^/]+)", re.IGNORECASE)
_GITHUB_REPO_HTML_PATTERN = re.compile(r"https?://github\.com/(?P<owner>[^/]+)/(?P<repo>[^/#?]+)", re.IGNORECASE)
_BOUNTY_PREFIX_PATTERN = re.compile(
    r"(?i)(?P<currency>\$|usd|eur|gbp|eth|btc|usdc|usdt|dai|op|arb|sol)\s*(?P<first>\d[\d,._]*(?:\.\d+)?)"
    r"(?:\s*-\s*(?P<second>\d[\d,._]*(?:\.\d+)?))?"
)
_BOUNTY_SUFFIX_PATTERN = re.compile(
    r"(?i)(?P<first>\d[\d,._]*(?:\.\d+)?)\s*(?:-\s*(?P<second>\d[\d,._]*(?:\.\d+)?))?\s*"
    r"(?P<currency>usd|eur|gbp|eth|btc|usdc|usdt|dai|op|arb|sol)"
)
_IP_CHECK_ENDPOINTS = (
    "https://api.ipify.org?format=json",
    "https://httpbin.org/ip",
)
_RETRYABLE_NETWORK_ERRORS = (
    requests.exceptions.Timeout,
    requests.exceptions.ProxyError,
    requests.exceptions.ConnectionError,
)
_TRANSIENT_CURL_ERRORS = (
    "ConnectTimeout",
    "ReadTimeout",
    "ProxyError",
    "ConnectionError",
    "Timeout",
)
_LOGIN_URL_HINTS = ("login", "log-in", "signin", "sign-in", "auth")
_LOGIN_BODY_HINTS = (
    "sign in",
    "log in",
    "continue with google",
    "password",
    "forgot password",
)
_DOMAIN_LAST_REQUEST_AT: dict[str, float] = {}
_SOURCE_RATE_LIMIT_UNTIL: dict[str, float] = {}
_DEFAULT_RATE_LIMIT_COOLDOWN_SECONDS = 15 * 60
_DEFAULT_REDDIT_SOURCE_DELAY_SECONDS = 90
_REDDIT_RATE_LIMIT_COOLDOWN_SECONDS = (60 * 60, 6 * 60 * 60, 24 * 60 * 60)
_RUNTIME_STATE_PATH = Path(__file__).resolve().parent / "data" / "collector_runtime_state.json"
_RUNTIME_STATE_CACHE: dict[str, Any] | None = None
_LAST_REDDIT_SOURCE_AT: float | None = None


@dataclass(slots=True)
class FetchDiagnostics:
    use_warmup: bool = False
    allow_curl_cffi_fallback: bool = False
    warmup_ok: bool = False
    cookies_received: bool = False
    transport_used: str = "requests"
    fallback_used: bool = False
    fallback_reason: str = ""
    requests_status_code: int | None = None
    curl_cffi_status_code: int | None = None
    curl_cffi_error_type: str = ""
    error_type: str = ""
    recommendation: str = "keep"
    soft_failure: bool = False
    cooldown_until: str = ""
    request_method: str = "GET"
    request_url: str = ""
    request_headers: dict[str, str] = field(default_factory=dict)
    request_user_agent: str = ""
    request_started_at: str = ""
    request_elapsed_ms: int | None = None
    response_content_type: str = ""
    skipped_due_to_cooldown: bool = False
    if_none_match_sent: bool = False
    if_modified_since_sent: bool = False
    not_modified: bool = False
    consecutive_rate_limited: int = 0

    def as_dict(self) -> dict[str, Any]:
        return {
            "use_warmup": self.use_warmup,
            "allow_curl_cffi_fallback": self.allow_curl_cffi_fallback,
            "warmup_ok": self.warmup_ok,
            "cookies_received": self.cookies_received,
            "transport_used": self.transport_used,
            "fallback_used": self.fallback_used,
            "fallback_reason": self.fallback_reason,
            "requests_status_code": self.requests_status_code,
            "curl_cffi_status_code": self.curl_cffi_status_code,
            "curl_cffi_error_type": self.curl_cffi_error_type,
            "error_type": self.error_type,
            "recommendation": self.recommendation,
            "soft_failure": self.soft_failure,
            "cooldown_until": self.cooldown_until,
            "request_method": self.request_method,
            "request_url": self.request_url,
            "request_headers": dict(self.request_headers),
            "request_user_agent": self.request_user_agent,
            "request_started_at": self.request_started_at,
            "request_elapsed_ms": self.request_elapsed_ms,
            "response_content_type": self.response_content_type,
            "skipped_due_to_cooldown": self.skipped_due_to_cooldown,
            "if_none_match_sent": self.if_none_match_sent,
            "if_modified_since_sent": self.if_modified_since_sent,
            "not_modified": self.not_modified,
            "consecutive_rate_limited": self.consecutive_rate_limited,
        }


@dataclass(slots=True)
class FetchResult:
    text: str
    content_type: str
    diagnostics: FetchDiagnostics = field(default_factory=FetchDiagnostics)


@dataclass(slots=True)
class CollectionOutcome:
    leads: list[Lead]
    diagnostics: dict[str, Any] = field(default_factory=dict)


class CollectionError(RuntimeError):
    def __init__(self, code: str, message: str = "", *, diagnostics: Mapping[str, Any] | None = None) -> None:
        super().__init__(message or code)
        self.code = code
        self.diagnostics = dict(diagnostics or {})


def _normalize_spaces(value: str) -> str:
    return re.sub(r"\s+", " ", value or "").strip()


def _html_to_text(value: str) -> str:
    text = html.unescape(str(value or ""))
    if not text:
        return ""

    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = _HTML_BREAK_TAG_PATTERN.sub("\n", text)
    text = _HTML_LIST_ITEM_OPEN_PATTERN.sub("\n- ", text)
    text = _HTML_LIST_ITEM_CLOSE_PATTERN.sub("\n", text)
    text = _HTML_BLOCK_TAG_PATTERN.sub("\n", text)
    text = _HTML_TAG_PATTERN.sub(" ", text)

    normalized_lines = [_normalize_spaces(line) for line in text.split("\n")]
    compact_lines = [line for line in normalized_lines if line and line != "-"]
    return "\n".join(compact_lines).strip()


def _strip_html(value: str) -> str:
    return _html_to_text(value)


def _derive_title(text: str, fallback: str) -> str:
    cleaned = _normalize_spaces(text.replace("\n", " "))
    if not cleaned:
        return fallback
    for separator in (". ", "! ", "? ", "\n"):
        head = cleaned.split(separator, 1)[0].strip()
        if len(head) >= 24:
            return head[:140]
    return cleaned[:140]


def _dedupe_strings(values: Iterable[str]) -> list[str]:
    return list(dict.fromkeys(value for value in values if value))


def _resolve_collect_limit(source: RadarSource, settings: Mapping[str, Any], default: int = 20) -> int:
    global_limit = int(settings.get("max_items_per_source", default) or default)
    source_limit = source.max_items_per_day or global_limit
    return max(1, min(source_limit, global_limit))


def _coerce_datetime(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        return value
    if value in (None, ""):
        return None
    if isinstance(value, (int, float)):
        timestamp = float(value)
        if timestamp > 1_000_000_000_000:
            timestamp /= 1000.0
        return datetime.fromtimestamp(timestamp, tz=timezone.utc)

    text = str(value).strip()
    if not text:
        return None
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        return datetime.fromisoformat(text)
    except ValueError:
        try:
            return parsedate_to_datetime(text)
        except (TypeError, ValueError, IndexError):
            return None


def _as_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _parse_retry_after_seconds(value: Any) -> int | None:
    if value in (None, ""):
        return None

    text = str(value).strip()
    if not text:
        return None
    if text.isdigit():
        return max(0, int(text))

    retry_at = _coerce_datetime(text)
    retry_at_utc = _as_utc(retry_at)
    if retry_at_utc is None:
        return None
    delta_seconds = int((retry_at_utc - datetime.now(timezone.utc)).total_seconds())
    return max(0, delta_seconds)


def _format_rate_limit_until(until_ts: float) -> str:
    return datetime.fromtimestamp(until_ts, tz=timezone.utc).replace(microsecond=0).isoformat()


def _empty_runtime_state() -> dict[str, Any]:
    return {"rate_limit": {}, "http_cache": {}}


def _load_runtime_state() -> dict[str, Any]:
    global _RUNTIME_STATE_CACHE
    if _RUNTIME_STATE_CACHE is not None:
        return _RUNTIME_STATE_CACHE

    state = _empty_runtime_state()
    if _RUNTIME_STATE_PATH.exists():
        try:
            payload = json.loads(_RUNTIME_STATE_PATH.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            payload = {}
        if isinstance(payload, Mapping):
            for bucket_name in ("rate_limit", "http_cache"):
                bucket = payload.get(bucket_name)
                if isinstance(bucket, Mapping):
                    state[bucket_name] = {
                        str(key): dict(value)
                        for key, value in bucket.items()
                        if isinstance(value, Mapping)
                    }
    _RUNTIME_STATE_CACHE = state
    return state


def _save_runtime_state(state: Mapping[str, Any]) -> None:
    global _RUNTIME_STATE_CACHE
    _RUNTIME_STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "rate_limit": dict(state.get("rate_limit", {})) if isinstance(state.get("rate_limit"), Mapping) else {},
        "http_cache": dict(state.get("http_cache", {})) if isinstance(state.get("http_cache"), Mapping) else {},
    }
    _RUNTIME_STATE_PATH.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    _RUNTIME_STATE_CACHE = payload


def _is_reddit_source(source: RadarSource | None) -> bool:
    if source is None:
        return False
    platform = str(source.raw_config.get("platform", "")).strip().lower()
    parser_type = (source.parser_type or source.source_type or "").strip().lower()
    return platform == "reddit" or parser_type == "reddit_rss"


def _get_runtime_bucket(bucket_name: str, source: RadarSource) -> tuple[dict[str, Any], dict[str, Any]]:
    state = _load_runtime_state()
    bucket = state.setdefault(bucket_name, {})
    if not isinstance(bucket, dict):
        bucket = {}
        state[bucket_name] = bucket
    source_state = bucket.setdefault(source.id, {})
    if not isinstance(source_state, dict):
        source_state = {}
        bucket[source.id] = source_state
    return state, source_state


def _reset_rate_limit_state(source: RadarSource) -> None:
    _SOURCE_RATE_LIMIT_UNTIL.pop(source.id, None)
    if not _is_reddit_source(source):
        return
    state, source_state = _get_runtime_bucket("rate_limit", source)
    source_state["consecutive_429"] = 0
    source_state.pop("cooldown_until_ts", None)
    _save_runtime_state(state)


def _get_consecutive_rate_limit_count(source: RadarSource) -> int:
    if not _is_reddit_source(source):
        return 0
    _, source_state = _get_runtime_bucket("rate_limit", source)
    try:
        return max(0, int(source_state.get("consecutive_429", 0) or 0))
    except (TypeError, ValueError):
        return 0


def _reddit_cooldown_seconds(consecutive_429: int) -> int:
    normalized = max(1, int(consecutive_429))
    index = min(normalized, len(_REDDIT_RATE_LIMIT_COOLDOWN_SECONDS)) - 1
    return _REDDIT_RATE_LIMIT_COOLDOWN_SECONDS[index]


def _apply_rate_limit_cooldown(source: RadarSource, retry_after: Any = None) -> str:
    cooldown_seconds = _parse_retry_after_seconds(retry_after)
    if _is_reddit_source(source):
        state, source_state = _get_runtime_bucket("rate_limit", source)
        consecutive_429 = _get_consecutive_rate_limit_count(source) + 1
        source_state["consecutive_429"] = consecutive_429
        cooldown_seconds = max(cooldown_seconds or 0, _reddit_cooldown_seconds(consecutive_429))
        until_ts = time.time() + cooldown_seconds
        source_state["cooldown_until_ts"] = until_ts
        source_state["last_429_at"] = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
        _SOURCE_RATE_LIMIT_UNTIL[source.id] = until_ts
        _save_runtime_state(state)
        return _format_rate_limit_until(until_ts)
    if cooldown_seconds is None or cooldown_seconds <= 0:
        cooldown_seconds = _DEFAULT_RATE_LIMIT_COOLDOWN_SECONDS
    until_ts = time.time() + cooldown_seconds
    _SOURCE_RATE_LIMIT_UNTIL[source.id] = until_ts
    return _format_rate_limit_until(until_ts)


def _get_active_rate_limit_cooldown(source: RadarSource) -> str:
    if _is_reddit_source(source):
        state, source_state = _get_runtime_bucket("rate_limit", source)
        raw_until = source_state.get("cooldown_until_ts")
        try:
            until_ts = float(raw_until) if raw_until not in (None, "") else None
        except (TypeError, ValueError):
            until_ts = None
        if until_ts is None:
            return ""
        if until_ts <= time.time():
            source_state.pop("cooldown_until_ts", None)
            _save_runtime_state(state)
            _SOURCE_RATE_LIMIT_UNTIL.pop(source.id, None)
            return ""
        _SOURCE_RATE_LIMIT_UNTIL[source.id] = until_ts
        return _format_rate_limit_until(until_ts)
    until_ts = _SOURCE_RATE_LIMIT_UNTIL.get(source.id)
    if until_ts is None:
        return ""
    if until_ts <= time.time():
        _SOURCE_RATE_LIMIT_UNTIL.pop(source.id, None)
        return ""
    return _format_rate_limit_until(until_ts)


def _get_lookback_cutoff(settings: Mapping[str, Any], source: RadarSource | None = None) -> datetime | None:
    source_lookback = None
    if source is not None:
        try:
            source_lookback = int(source.raw_config.get("lookback_hours", 0) or 0)
        except (TypeError, ValueError):
            source_lookback = None
    if source_lookback is not None and source_lookback > 0:
        return datetime.now(timezone.utc) - timedelta(hours=source_lookback)
    try:
        lookback_hours = int(settings.get("scan_lookback_hours", 0) or 0)
    except (TypeError, ValueError):
        return None
    if lookback_hours <= 0:
        return None
    return datetime.now(timezone.utc) - timedelta(hours=lookback_hours)


def _filter_leads_for_lookback(
    leads: list[Lead],
    settings: Mapping[str, Any],
    source: RadarSource | None = None,
) -> tuple[list[Lead], dict[str, Any]]:
    cutoff = _get_lookback_cutoff(settings, source)
    filtered: list[Lead] = []
    skipped_old_count = 0
    missing_date_count = 0
    oldest: datetime | None = None
    newest: datetime | None = None

    for lead in leads:
        published_at = _as_utc(_coerce_datetime(lead.published_at))
        lead.published_at = published_at
        if published_at is None:
            missing_date_count += 1
            filtered.append(lead)
            continue

        if oldest is None or published_at < oldest:
            oldest = published_at
        if newest is None or published_at > newest:
            newest = published_at

        if cutoff is not None and published_at < cutoff:
            skipped_old_count += 1
            continue
        filtered.append(lead)

    diagnostics = {
        "oldest_published_at": oldest.isoformat() if oldest is not None else "",
        "newest_published_at": newest.isoformat() if newest is not None else "",
        "skipped_old_count": skipped_old_count,
        "missing_date_count": missing_date_count,
        "items_after_date_filter": len(filtered),
    }
    return filtered, diagnostics


def _source_reference(source: RadarSource) -> str:
    return source.telegram_username or normalize_telegram_handle(source.handle or source.url).lstrip("@")


def _build_public_telegram_url(source: RadarSource) -> str:
    if source.public_url:
        return source.public_url
    username = _source_reference(source)
    if username:
        return f"https://t.me/s/{username}"
    return ""


def _lead_from_payload(source: RadarSource, payload: Mapping[str, Any]) -> Lead:
    return Lead.from_payload(
        {
            "source_id": source.id,
            "source_type": source.parser_type or source.source_type,
            "source_priority": source.priority,
            "source_title": source.display_title,
            **dict(payload),
        },
        source=source,
    )


def _find_xml_text(item: ET.Element, *names: str) -> str:
    for name in names:
        value = item.findtext(name, default="")
        if value:
            return str(value)
    return ""


def _find_xml_link(item: ET.Element) -> str:
    link = _find_xml_text(item, "link", f"{_ATOM_NS}link")
    if link:
        return link.strip()

    for name in ("link", f"{_ATOM_NS}link"):
        for link_node in item.findall(name):
            href = str(link_node.attrib.get("href", "") or link_node.text or "").strip()
            rel = str(link_node.attrib.get("rel", "alternate") or "alternate").strip().lower()
            if href and rel in {"", "alternate"}:
                return href

    return ""


def _extract_html_urls(value: str) -> list[str]:
    return _dedupe_strings(
        [
            html.unescape(match.group("href")).strip()
            for match in _HTML_HREF_PATTERN.finditer(value or "")
            if html.unescape(match.group("href")).strip()
        ]
    )


def _extract_text_urls(values: Iterable[str]) -> list[str]:
    urls: list[str] = []
    for value in values:
        for match in _URL_PATTERN.findall(value or ""):
            candidate = match.rstrip(".,);]")
            if candidate.startswith("www."):
                candidate = f"https://{candidate}"
            urls.append(candidate)
    return _dedupe_strings(urls)


def _normalize_url(url: str) -> str:
    candidate = html.unescape(str(url or "").strip())
    if not candidate:
        return ""
    parsed = parse.urlparse(candidate)
    if not parsed.scheme:
        return ""
    return candidate


def _normalize_currency_code(value: Any) -> str:
    code = _coerce_string(value).upper()
    if not code:
        return ""
    if code == "$":
        return "USD"
    aliases = {
        "US$": "USD",
        "EURS": "EUR",
    }
    return aliases.get(code, code)


def _parse_numeric_amount(value: Any) -> float | None:
    text = _coerce_string(value).replace("_", "")
    if not text:
        return None
    cleaned = re.sub(r"[^\d.,]", "", text)
    if not cleaned:
        return None
    if "," in cleaned and "." in cleaned:
        if cleaned.rfind(",") > cleaned.rfind("."):
            cleaned = cleaned.replace(".", "").replace(",", ".")
        else:
            cleaned = cleaned.replace(",", "")
    elif cleaned.count(",") > 1:
        cleaned = cleaned.replace(",", "")
    elif "," in cleaned:
        head, tail = cleaned.rsplit(",", 1)
        if len(tail) == 3:
            cleaned = head.replace(",", "") + tail
        else:
            cleaned = head.replace(",", "") + "." + tail
    try:
        return float(cleaned)
    except ValueError:
        return None


def _format_amount(value: float) -> str:
    return str(int(value)) if float(value).is_integer() else f"{value:g}"


def _extract_reward_amount(*values: Any) -> tuple[str, float | None, str]:
    text = " ".join(_flatten_text_values(*values))
    if not text:
        return "", None, ""

    for pattern in (_BOUNTY_PREFIX_PATTERN, _BOUNTY_SUFFIX_PATTERN):
        match = pattern.search(text)
        if not match:
            continue
        currency = _normalize_currency_code(match.group("currency"))
        first = _parse_numeric_amount(match.group("first"))
        second = _parse_numeric_amount(match.groupdict().get("second"))
        if first is None:
            continue
        if second is not None:
            return (f"{currency} {_format_amount(first)}-{_format_amount(second)}".strip(), second, currency)
        return (f"{currency} {_format_amount(first)}".strip(), first, currency)

    return "", None, ""


def _extract_json_blobs_from_html(html_text: str) -> list[Any]:
    blobs: list[Any] = []
    for match in _SCRIPT_TAG_PATTERN.finditer(html_text or ""):
        body = html.unescape(match.group("body") or "").strip()
        if not body or body.startswith("<"):
            continue
        if body.startswith("window.__NUXT__="):
            body = body.split("=", 1)[-1].rstrip(" ;")
        if body.startswith("window.__NEXT_DATA__="):
            body = body.split("=", 1)[-1].rstrip(" ;")
        if body.startswith("self.__next_f.push("):
            continue
        if body[0] not in "{[":
            continue
        try:
            blobs.append(json.loads(body))
        except json.JSONDecodeError:
            continue
    return blobs


def _iter_mapping_nodes(value: Any) -> Iterable[Mapping[str, Any]]:
    if isinstance(value, Mapping):
        yield value
        for nested in value.values():
            yield from _iter_mapping_nodes(nested)
    elif isinstance(value, (list, tuple)):
        for nested in value:
            yield from _iter_mapping_nodes(nested)


def _iter_structured_bounty_entries(value: Any) -> Iterable[Mapping[str, Any]]:
    marker_keys = {
        "title",
        "issueTitle",
        "issue_title",
        "issueUrl",
        "issue_url",
        "githubIssueUrl",
        "github_issue_url",
        "pendingPrice",
        "reward",
        "bounty",
        "platform",
        "programmingLanguages",
    }
    if isinstance(value, list):
        for nested in value:
            if isinstance(nested, Mapping) and any(key in nested for key in marker_keys):
                yield nested
            else:
                yield from _iter_structured_bounty_entries(nested)
        return
    if not isinstance(value, Mapping):
        return

    if any(key in value for key in marker_keys):
        yield value
        return

    for nested in value.values():
        yield from _iter_structured_bounty_entries(nested)


def _source_queries(source: RadarSource) -> list[str]:
    raw_queries = source.raw_config.get("queries")
    if isinstance(raw_queries, list):
        queries = [_coerce_string(item) for item in raw_queries]
        queries = [query for query in queries if query]
        if queries:
            return queries
    query = _coerce_string(source.raw_config.get("query") or source.query)
    return [query] if query else []


def _repo_full_name_from_urls(*values: Any) -> str:
    for value in values:
        text = _coerce_string(value)
        if not text:
            continue
        for pattern in (_GITHUB_REPO_API_PATTERN, _GITHUB_REPO_HTML_PATTERN):
            match = pattern.search(text)
            if match:
                owner = match.group("owner").strip()
                repo = match.group("repo").strip()
                return f"{owner}/{repo}"
    return ""


def _extract_contact_signals(*values: Any) -> list[str]:
    text_values = _flatten_text_values(*values)
    joined = "\n".join(text_values)
    urls = _extract_text_urls(text_values)
    signals: list[str] = []

    if _EMAIL_PATTERN.search(joined):
        signals.append("email")
    if _TELEGRAM_PATTERN.search(joined):
        signals.append("telegram")
    if _DISCORD_PATTERN.search(joined) or "discord" in joined.casefold():
        signals.append("discord")
    if any("github.com" in url.casefold() for url in urls):
        signals.append("github_issue_or_repo")

    for url in urls:
        host = parse.urlparse(url).netloc.casefold()
        if host.startswith("www."):
            host = host[4:]
        if host and host not in {"github.com", "discord.gg", "discord.com", "t.me", "telegram.me"} and "." in host:
            signals.append("project_domain")
            break

    return _dedupe_strings(signals)


def _extract_bounty_candidate_values(item: Mapping[str, Any]) -> dict[str, Any]:
    reward_mapping = item.get("reward") if isinstance(item.get("reward"), Mapping) else {}
    bounty_mapping = item.get("bounty") if isinstance(item.get("bounty"), Mapping) else {}
    pending_price_mapping = item.get("pendingPrice") if isinstance(item.get("pendingPrice"), Mapping) else {}
    amount_text, amount_value, currency = _extract_reward_amount(
        item.get("amount"),
        item.get("rewardAmount"),
        item.get("reward_amount"),
        item.get("bountyAmount"),
        item.get("bounty_amount"),
        item.get("currency"),
        item.get("currencyCode"),
        item.get("rewardCurrency"),
        item.get("reward_currency"),
        reward_mapping,
        bounty_mapping,
        item.get("reward"),
        item.get("bounty"),
        item.get("payout"),
        item.get("prize"),
        item.get("title"),
        item.get("description"),
        item.get("body"),
    )
    if amount_value is None and pending_price_mapping:
        raw_value = pending_price_mapping.get("value")
        unit = _coerce_string(pending_price_mapping.get("unit"))
        try:
            numeric_value = float(raw_value)
        except (TypeError, ValueError):
            numeric_value = None
        normalized_unit = unit.casefold()
        if numeric_value is not None and normalized_unit.endswith("_cent"):
            currency = normalized_unit[: -len("_cent")].upper()
            amount_value = numeric_value / 100.0
        elif numeric_value is not None and unit:
            currency = unit.upper()
            amount_value = numeric_value
    if not currency:
        currency = _normalize_currency_code(
            item.get("currency")
            or item.get("currencyCode")
            or item.get("rewardCurrency")
            or item.get("reward_currency")
            or reward_mapping.get("currency")
            or bounty_mapping.get("currency")
        )
    if not amount_text and amount_value is not None and currency:
        amount_text = f"{currency} {_format_amount(amount_value)}"
    return {
        "budget": amount_text,
        "amount": amount_value,
        "currency": currency,
    }


def _is_reddit_url(url: str) -> bool:
    host = parse.urlparse(url).netloc.casefold()
    if host.startswith("www."):
        host = host[4:]
    return host in {"reddit.com", "redd.it"} or host.endswith(".reddit.com")


def _is_hn_url(url: str) -> bool:
    host = parse.urlparse(url).netloc.casefold()
    if host.startswith("www."):
        host = host[4:]
    return host in {"news.ycombinator.com", "hn.algolia.com"} or host.endswith(".ycombinator.com")


def _extract_subreddit(value: str) -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    match = re.search(r"/r/([A-Za-z0-9_]+)/", text)
    if match:
        return match.group(1)
    return ""


def _coerce_string(value: Any) -> str:
    return _normalize_spaces(str(value or ""))


def _coerce_string_list(value: Any) -> list[str]:
    if isinstance(value, list):
        result: list[str] = []
        for item in value:
            if isinstance(item, Mapping):
                result.append(_coerce_string(item.get("name") or item.get("label") or item.get("value")))
            else:
                result.append(_coerce_string(item))
        return _dedupe_strings([item for item in result if item])
    if isinstance(value, tuple):
        return _coerce_string_list(list(value))
    text = _coerce_string(value)
    return [text] if text else []


def _flatten_text_values(*values: Any) -> list[str]:
    result: list[str] = []
    for value in values:
        if isinstance(value, Mapping):
            result.extend(_flatten_text_values(*value.values()))
        elif isinstance(value, (list, tuple, set)):
            result.extend(_flatten_text_values(*value))
        else:
            text = _coerce_string(value)
            if text:
                result.append(text)
    return result


def _first_non_empty(*values: Any) -> str:
    for value in values:
        text = _coerce_string(value)
        if text:
            return text
    return ""


def _first_url(*values: Any) -> str:
    for value in values:
        candidate = _normalize_url(str(value or ""))
        if candidate:
            return candidate
    return ""


def _get_nested(mapping: Mapping[str, Any] | None, *path: str) -> Any:
    current: Any = mapping
    for key in path:
        if not isinstance(current, Mapping):
            return None
        current = current.get(key)
    return current


def _stringify_salary(*values: Any) -> str:
    for value in values:
        if isinstance(value, Mapping):
            minimum = value.get("min") or value.get("minimum")
            maximum = value.get("max") or value.get("maximum")
            currency = _coerce_string(value.get("currency") or value.get("currency_code") or value.get("symbol"))
            if minimum not in (None, "") or maximum not in (None, ""):
                prefix = f"{currency} " if currency else ""
                return f"{prefix}{minimum or 0}-{maximum or 0}".strip()
        text = _coerce_string(value)
        if text:
            return text
    return ""


def _infer_company_from_title(title: str) -> str:
    normalized = _coerce_string(title)
    if not normalized:
        return ""
    for marker in (" at ", " @ "):
        if marker in normalized:
            company = normalized.rsplit(marker, 1)[-1].strip(" -|:")
            if 1 <= len(company) <= 80:
                return company
    return ""


def _source_query_params(source: RadarSource) -> dict[str, Any]:
    params = source.raw_config.get("params", {})
    if isinstance(params, Mapping):
        return {str(key): value for key, value in params.items()}
    return {}


def _build_request_url(source: RadarSource, extra_params: Mapping[str, Any] | None = None) -> str:
    url_parts = list(parse.urlparse(source.url))
    existing_params: dict[str, Any] = dict(parse.parse_qsl(url_parts[4], keep_blank_values=True))
    merged_params: dict[str, Any] = {
        **existing_params,
        **_source_query_params(source),
    }
    if source.query and "query" not in merged_params:
        merged_params["query"] = source.query
    if extra_params:
        merged_params.update({str(key): value for key, value in extra_params.items() if value not in (None, "")})

    encoded_pairs: list[tuple[str, str]] = []
    for key, value in merged_params.items():
        if isinstance(value, (list, tuple)):
            encoded_pairs.extend((str(key), str(item)) for item in value if item not in (None, ""))
        else:
            encoded_pairs.append((str(key), str(value)))
    url_parts[4] = parse.urlencode(encoded_pairs, doseq=True)
    return parse.urlunparse(url_parts)


def _parse_generic_rss_items(source: RadarSource, items: list[ET.Element], limit: int) -> list[Lead]:
    leads: list[Lead] = []
    for item in items[:limit]:
        title = _normalize_spaces(_find_xml_text(item, "title", f"{_ATOM_NS}title"))
        description = _normalize_spaces(
            _find_xml_text(
                item,
                "description",
                "summary",
                f"{_ATOM_NS}summary",
                f"{_CONTENT_NS}encoded",
            )
        )
        link = _find_xml_link(item)
        published_at = _coerce_datetime(
            _find_xml_text(
                item,
                "pubDate",
                "published",
                "updated",
                f"{_ATOM_NS}published",
                f"{_ATOM_NS}updated",
            )
        )
        if not title and not description:
            continue

        leads.append(
            _lead_from_payload(
                source,
                {
                    "title": title or _derive_title(description, source.display_title),
                    "text": description or title,
                    "url": link or source.url,
                    "author": source.display_title,
                    "published_at": published_at.isoformat() if published_at else None,
                    "raw_payload": {
                        "via": "rss",
                        "source_id": source.id,
                    },
                },
            )
        )
    return leads


def _parse_generic_job_rss_items(source: RadarSource, items: list[ET.Element], limit: int) -> list[Lead]:
    leads: list[Lead] = []
    for item in items[:limit]:
        title = _normalize_spaces(_find_xml_text(item, "title", f"{_ATOM_NS}title"))
        summary_html = _find_xml_text(
            item,
            "description",
            "summary",
            f"{_ATOM_NS}summary",
            f"{_ATOM_NS}content",
            f"{_CONTENT_NS}encoded",
        )
        content_text = _strip_html(summary_html)
        source_url = _find_xml_link(item) or source.url
        published_at = _coerce_datetime(
            _find_xml_text(
                item,
                "pubDate",
                "published",
                "updated",
                f"{_ATOM_NS}published",
                f"{_ATOM_NS}updated",
            )
        )
        external_urls = _dedupe_strings(
            [url for url in (_normalize_url(url) for url in _extract_html_urls(summary_html)) if url]
        )
        company = _infer_company_from_title(title)
        apply_url = _first_url(*external_urls, source_url)
        if not title and not content_text:
            continue

        leads.append(
            _lead_from_payload(
                source,
                {
                    "title": title or _derive_title(content_text, source.display_title),
                    "text": content_text or title,
                    "url": apply_url or source_url,
                    "author": company or source.display_title,
                    "published_at": published_at.isoformat() if published_at else None,
                    "raw_payload": {
                        "via": "generic_job_rss",
                        "platform": source.raw_config.get("platform", ""),
                        "parser": "generic_job_rss",
                        "source_id": source.id,
                        "company": company,
                        "apply_url": apply_url,
                        "source_url": source_url,
                        "external_urls": external_urls,
                        "summary_html": summary_html,
                    },
                },
            )
        )
    return leads


def _parse_reddit_rss_items(source: RadarSource, items: list[ET.Element], limit: int) -> list[Lead]:
    leads: list[Lead] = []
    required_title_markers = [
        str(marker).strip().casefold()
        for marker in source.raw_config.get("required_title_markers", [])
        if str(marker).strip()
    ]
    for item in items[:limit]:
        title = _normalize_spaces(_find_xml_text(item, "title", f"{_ATOM_NS}title"))
        summary_html = _find_xml_text(
            item,
            "description",
            "summary",
            f"{_ATOM_NS}summary",
            f"{_ATOM_NS}content",
            f"{_CONTENT_NS}encoded",
        )
        content_text = _strip_html(summary_html)
        reddit_permalink = _normalize_url(_find_xml_link(item)) or source.url
        published_at = _coerce_datetime(
            _find_xml_text(
                item,
                "pubDate",
                "published",
                "updated",
                f"{_ATOM_NS}published",
                f"{_ATOM_NS}updated",
            )
        )
        author = _normalize_spaces(_find_xml_text(item, "author", f"{_ATOM_NS}author/{_ATOM_NS}name"))
        raw_urls = [_normalize_url(url) for url in _extract_html_urls(summary_html)]
        external_urls = _dedupe_strings([url for url in raw_urls if url and not _is_reddit_url(url)])
        subreddit = (
            _extract_subreddit(reddit_permalink)
            or _normalize_spaces(_find_xml_text(item, "category", f"{_ATOM_NS}category"))
            or _extract_subreddit(source.url)
        )
        if required_title_markers and not any(marker in title.casefold() for marker in required_title_markers):
            continue
        if not title and not content_text:
            continue

        leads.append(
            _lead_from_payload(
                source,
                {
                    "title": title or _derive_title(content_text, source.display_title),
                    "text": content_text or title,
                    "url": reddit_permalink,
                    "author": author,
                    "published_at": published_at.isoformat() if published_at else None,
                    "raw_payload": {
                        "via": "reddit_rss",
                        "platform": "reddit",
                        "parser": "reddit_rss",
                        "source_id": source.id,
                        "subreddit": subreddit,
                        "reddit_permalink": reddit_permalink,
                        "external_urls": external_urls,
                        "summary_html": summary_html,
                        "author": author,
                    },
                },
            )
        )
    return leads


def _parse_hn_algolia_items(source: RadarSource, payload: Any, limit: int) -> tuple[list[Lead], dict[str, int]]:
    if not isinstance(payload, Mapping):
        return [], {"hn_thread_artifact": 0, "hn_show_or_news_artifact": 0}
    entries = payload.get("hits") or payload.get("results") or payload.get("items") or []
    if not isinstance(entries, list):
        return [], {"hn_thread_artifact": 0, "hn_show_or_news_artifact": 0}

    leads: list[Lead] = []
    skipped = {"hn_thread_artifact": 0, "hn_show_or_news_artifact": 0}
    for item in entries[:limit]:
        if not isinstance(item, Mapping):
            continue
        title = _coerce_string(item.get("title"))
        story_title = _coerce_string(item.get("story_title"))
        text_html = _first_non_empty(item.get("comment_text"), item.get("story_text"))
        text = _strip_html(text_html)
        normalized_story_title = story_title.casefold()
        normalized_title = title.casefold()
        is_hiring_thread_entry = normalized_story_title.startswith("ask hn: who is hiring?") or normalized_title.startswith(
            "ask hn: who is hiring?"
        )
        if not is_hiring_thread_entry:
            skipped["hn_show_or_news_artifact"] += 1
            continue
        if not _coerce_string(item.get("comment_text")):
            skipped["hn_thread_artifact"] += 1
            continue
        if normalized_title.startswith(("show hn:", "launch hn:", "tell hn:")):
            skipped["hn_show_or_news_artifact"] += 1
            continue

        external_url = _first_url(item.get("url"), item.get("story_url"))
        object_id = _coerce_string(item.get("objectID"))
        hn_url = f"https://news.ycombinator.com/item?id={object_id}" if object_id else source.url
        external_urls = _dedupe_strings(
            [
                url
                for url in (
                    _normalize_url(url)
                    for url in [external_url, *_extract_html_urls(text_html), *_extract_text_urls([text, external_url])]
                )
                if url and not _is_hn_url(url)
            ]
        )
        published_at = _coerce_datetime(item.get("created_at") or item.get("created_at_i"))
        author = _coerce_string(item.get("author"))
        if not title and not story_title and not text:
            continue
        lead_title = title
        if not lead_title or normalized_story_title.startswith("ask hn: who is hiring?"):
            lead_title = _derive_title(text, source.display_title)

        leads.append(
            _lead_from_payload(
                source,
                {
                    "title": lead_title or title or story_title or source.display_title,
                    "text": text or title or story_title,
                    "url": external_url or hn_url,
                    "author": author,
                    "published_at": published_at.isoformat() if published_at else None,
                    "raw_payload": {
                        "via": "hn_algolia",
                        "parser": "hn_algolia",
                        "source_id": source.id,
                        "hn_url": hn_url,
                        "external_urls": external_urls,
                        "story_title": story_title,
                        "item": dict(item),
                    },
                },
            )
        )
    return leads, skipped


def _parse_himalayas_items(source: RadarSource, payload: Any, limit: int) -> list[Lead]:
    entries: Any
    if isinstance(payload, list):
        entries = payload
    elif isinstance(payload, Mapping):
        entries = payload.get("jobs") or payload.get("data") or payload.get("results") or payload.get("items") or []
    else:
        entries = []
    if not isinstance(entries, list):
        return []

    leads: list[Lead] = []
    for item in entries[:limit]:
        if not isinstance(item, Mapping):
            continue
        company_payload = item.get("company") if isinstance(item.get("company"), Mapping) else {}
        title = _html_to_text(_first_non_empty(item.get("title"), item.get("role"), item.get("position")))
        company = _html_to_text(_first_non_empty(
            item.get("company_name"),
            item.get("companyName"),
            _get_nested(company_payload, "name"),
        ))
        description = _html_to_text(item.get("description") or item.get("excerpt") or item.get("summary"))
        apply_url = _first_url(
            item.get("apply_url"),
            item.get("applyUrl"),
            item.get("application_url"),
            item.get("applicationLink"),
            item.get("url"),
            item.get("job_url"),
            item.get("guid"),
        )
        company_website = _first_url(
            item.get("company_website"),
            item.get("companyWebsite"),
            item.get("company_url"),
            _get_nested(company_payload, "website"),
            _get_nested(company_payload, "url"),
        )
        employment_type = _html_to_text(_first_non_empty(
            item.get("employment_type"),
            item.get("employmentType"),
            _get_nested(item, "employment", "type"),
        ))
        location = _html_to_text(_first_non_empty(
            item.get("location"),
            item.get("location_name"),
            item.get("region"),
            ", ".join(_coerce_string_list(item.get("locationRestrictions"))),
        ))
        timezone = _html_to_text(_first_non_empty(
            item.get("timezone"),
            item.get("timezone_name"),
            ", ".join(_coerce_string_list(item.get("timezoneRestrictions"))),
        ))
        salary = _html_to_text(_stringify_salary(
            item.get("salary"),
            item.get("salary_range"),
            item.get("compensation"),
            {
                "min": item.get("minSalary"),
                "max": item.get("maxSalary"),
                "currency": item.get("currency"),
            },
        ))
        salary_period = _coerce_string(item.get("salaryPeriod"))
        if salary and salary_period:
            salary = f"{salary}/{salary_period.casefold()}"
        tags = _coerce_string_list(
            item.get("tags")
            or item.get("keywords")
            or item.get("categories")
            or item.get("parentCategories")
        )
        published_at = _coerce_datetime(
            item.get("published_at")
            or item.get("published")
            or item.get("created_at")
            or item.get("createdAt")
            or item.get("date")
            or item.get("pubDate")
        )
        if not title and not description:
            continue

        leads.append(
            _lead_from_payload(
                source,
                {
                    "title": title or _derive_title(description, source.display_title),
                    "text": description or title,
                    "url": apply_url or company_website or source.url,
                    "author": company or source.display_title,
                    "published_at": published_at.isoformat() if published_at else None,
                    "budget": salary,
                    "raw_payload": {
                        "via": "himalayas_api",
                        "parser": "himalayas_api",
                        "source_id": source.id,
                        "company": company,
                        "apply_url": apply_url,
                        "company_website": company_website,
                        "employment_type": employment_type,
                        "location": location,
                        "timezone": timezone,
                        "salary": salary,
                        "tags": tags,
                        "item": dict(item),
                    },
                },
            )
        )
    return leads


def _parse_jobicy_items(source: RadarSource, payload: Any, limit: int) -> list[Lead]:
    entries: Any
    if isinstance(payload, list):
        entries = payload
    elif isinstance(payload, Mapping):
        entries = payload.get("jobs") or payload.get("data") or payload.get("results") or payload.get("items") or []
    else:
        entries = []
    if not isinstance(entries, list):
        return []

    leads: list[Lead] = []
    for item in entries[:limit]:
        if not isinstance(item, Mapping):
            continue
        title = _first_non_empty(item.get("title"), item.get("jobTitle"), item.get("position"))
        company = _first_non_empty(item.get("company"), item.get("companyName"))
        description = _coerce_string(item.get("description") or item.get("excerpt") or item.get("content"))
        apply_url = _first_url(item.get("apply_url"), item.get("applyUrl"), item.get("url"))
        job_url = _first_url(item.get("job_url"), item.get("jobUrl"), item.get("url"))
        location = _first_non_empty(item.get("location"), item.get("jobGeo"), item.get("candidate_required_location"))
        salary = _stringify_salary(
            item.get("salary"),
            item.get("salary_range"),
            item.get("annualSalary"),
        )
        tags = _coerce_string_list(item.get("tags"))
        categories = _coerce_string_list(item.get("category") or item.get("categories"))
        published_at = _coerce_datetime(
            item.get("published_at")
            or item.get("pubDate")
            or item.get("date")
            or item.get("created_at")
        )
        if not title and not description:
            continue

        leads.append(
            _lead_from_payload(
                source,
                {
                    "title": title or _derive_title(description, source.display_title),
                    "text": description or title,
                    "url": apply_url or job_url or source.url,
                    "author": company or source.display_title,
                    "published_at": published_at.isoformat() if published_at else None,
                    "budget": salary,
                    "raw_payload": {
                        "via": "jobicy_api",
                        "parser": "jobicy_api",
                        "source_id": source.id,
                        "company": company,
                        "apply_url": apply_url,
                        "job_url": job_url,
                        "location": location,
                        "salary": salary,
                        "tags": tags,
                        "categories": categories,
                        "item": dict(item),
                    },
                },
            )
        )
    return leads


def _parse_remoteok_items(source: RadarSource, payload: Any, limit: int) -> list[Lead]:
    entries = payload if isinstance(payload, list) else []
    leads: list[Lead] = []
    for item in entries:
        if not isinstance(item, Mapping):
            continue
        title = _first_non_empty(item.get("position"), item.get("title"))
        if not title:
            continue
        company = _first_non_empty(item.get("company"), item.get("company_name"))
        description = _coerce_string(item.get("description") or item.get("summary") or title)
        job_url = _first_url(item.get("url"), item.get("apply_url"), item.get("applyUrl"))
        salary = _stringify_salary(
            item.get("salary"),
            {
                "min": item.get("salary_min"),
                "max": item.get("salary_max"),
                "currency": item.get("salary_currency"),
            },
        )
        tags = _coerce_string_list(item.get("tags"))
        location = _first_non_empty(item.get("location"), item.get("candidate_required_location"))
        published_at = _coerce_datetime(item.get("date") or item.get("published_at") or item.get("epoch"))

        leads.append(
            _lead_from_payload(
                source,
                {
                    "title": title,
                    "text": description,
                    "url": job_url or source.url,
                    "author": company or source.display_title,
                    "published_at": published_at.isoformat() if published_at else None,
                    "budget": salary,
                    "raw_payload": {
                        "via": "remoteok_api",
                        "parser": "remoteok_api",
                        "source_id": source.id,
                        "company": company,
                        "job_url": job_url,
                        "location": location,
                        "salary": salary,
                        "tags": tags,
                        "item": dict(item),
                    },
                },
            )
        )
        if len(leads) >= limit:
            break
    return leads


def _parse_github_issue_items(
    source: RadarSource,
    payload: Any,
    limit: int,
    *,
    query: str = "",
) -> list[Lead]:
    if not isinstance(payload, Mapping):
        return []
    entries = payload.get("items") or payload.get("results") or []
    if not isinstance(entries, list):
        return []

    leads: list[Lead] = []
    for item in entries:
        if not isinstance(item, Mapping):
            continue

        issue_url = _first_url(item.get("html_url"), item.get("url"))
        repo_api_url = _first_url(item.get("repository_url"))
        repo_full_name = _repo_full_name_from_urls(
            repo_api_url,
            issue_url,
            _get_nested(item, "repository", "html_url"),
        )
        repo_url = f"https://github.com/{repo_full_name}" if repo_full_name else _first_url(
            _get_nested(item, "repository", "html_url"),
            _get_nested(item, "repository", "url"),
        )
        title = _first_non_empty(item.get("title"))
        body = _coerce_string(item.get("body"))
        labels = _coerce_string_list(item.get("labels"))
        author = _first_non_empty(_get_nested(item, "user", "login"), item.get("author"))
        created_at = _coerce_datetime(item.get("created_at"))
        updated_at = _coerce_datetime(item.get("updated_at"))
        org_user = repo_full_name.split("/", 1)[0] if "/" in repo_full_name else ""
        raw_urls = _extract_text_urls([body, issue_url, repo_url])
        external_urls = _dedupe_strings(
            [url for url in (_normalize_url(candidate) for candidate in raw_urls) if url and "github.com" not in url.casefold()]
        )
        reward = _extract_bounty_candidate_values(item)
        contact_signals = _extract_contact_signals(body, issue_url, repo_url, *external_urls)
        if not title and not body:
            continue

        leads.append(
            _lead_from_payload(
                source,
                {
                    "title": title or _derive_title(body, source.display_title),
                    "text": body or title,
                    "url": issue_url or repo_url or source.url,
                    "author": author,
                    "published_at": created_at.isoformat() if created_at else None,
                    "budget": reward["budget"],
                    "contact_signals": contact_signals,
                    "raw_payload": {
                        "via": "github_issue",
                        "platform": "github",
                        "parser": "github_issue",
                        "source_id": source.id,
                        "query": query,
                        "issue_title": title,
                        "issue_body": body,
                        "issue_url": issue_url,
                        "repo_url": repo_url,
                        "repo_full_name": repo_full_name,
                        "org_user": org_user,
                        "labels": labels,
                        "author": author,
                        "created_at": created_at.isoformat() if created_at else "",
                        "updated_at": updated_at.isoformat() if updated_at else "",
                        "bounty_amount": reward["amount"],
                        "currency": reward["currency"],
                        "external_urls": external_urls,
                        "contact_signals": contact_signals,
                        "item": dict(item),
                    },
                },
            )
        )
        if len(leads) >= limit:
            break
    return leads


def _normalize_structured_bounty_item(
    source: RadarSource,
    item: Mapping[str, Any],
    *,
    parser_name: str,
) -> Lead | None:
    title = _first_non_empty(
        item.get("title"),
        item.get("name"),
        item.get("issueTitle"),
        item.get("issue_title"),
    )
    description = _first_non_empty(
        item.get("description"),
        item.get("body"),
        item.get("summary"),
        item.get("content"),
        item.get("issueBody"),
        item.get("issue_body"),
    )
    issue_url = _first_url(
        item.get("issue_url"),
        item.get("issueUrl"),
        item.get("issue_html_url"),
        item.get("githubIssueUrl"),
        item.get("github_issue_url"),
    )
    repo_url = _first_url(
        item.get("repo_url"),
        item.get("repoUrl"),
        item.get("repository_url"),
        item.get("repositoryUrl"),
        item.get("githubRepoUrl"),
        item.get("github_repo_url"),
        _get_nested(item, "project", "url"),
        _get_nested(item, "organization", "url"),
    )
    source_url = _first_url(item.get("source_url"), item.get("sourceUrl"), item.get("url"), item.get("permalink"))
    if not issue_url and source_url and "github.com/" in source_url.casefold():
        issue_url = source_url
    project = _first_non_empty(
        _get_nested(item, "organization", "name"),
        _get_nested(item, "project", "name"),
        item.get("project_name"),
        item.get("org"),
        item.get("projectName"),
        item.get("repo"),
        item.get("repository"),
        item.get("project"),
        item.get("organization"),
        _get_nested(item, "organization", "login"),
    )
    labels = _coerce_string_list(
        item.get("labels") or item.get("tags") or item.get("skills") or item.get("programmingLanguages")
    )
    created_at = _coerce_datetime(item.get("created_at") or item.get("createdAt") or item.get("published_at"))
    reward = _extract_bounty_candidate_values(item)
    repo_full_name = _repo_full_name_from_urls(repo_url, issue_url)
    raw_urls = _extract_text_urls([description, issue_url, repo_url, source_url])
    external_urls = _dedupe_strings(
        [url for url in (_normalize_url(candidate) for candidate in raw_urls) if url and "github.com" not in url.casefold()]
    )
    contact_signals = _extract_contact_signals(description, issue_url, repo_url, source_url, *external_urls)
    primary_url = issue_url or repo_url or source_url

    if not title and not description:
        return None
    if not primary_url and reward["amount"] is None and not project:
        return None

    return _lead_from_payload(
        source,
        {
            "title": title or _derive_title(description, source.display_title),
            "text": description or title,
            "url": primary_url or source.url,
            "author": project or source.display_title,
            "published_at": created_at.isoformat() if created_at else None,
            "budget": reward["budget"],
            "contact_signals": contact_signals,
            "raw_payload": {
                "via": parser_name,
                "platform": source.raw_config.get("platform", ""),
                "parser": parser_name,
                "source_id": source.id,
                "title": title,
                "description": description,
                "bounty_amount": reward["amount"],
                "currency": reward["currency"],
                "issue_url": issue_url,
                "repo_url": repo_url,
                "repo_full_name": repo_full_name,
                "project": project,
                "labels": labels,
                "created_at": created_at.isoformat() if created_at else "",
                "source_url": source_url or source.url,
                "external_urls": external_urls,
                "contact_signals": contact_signals,
                "item": dict(item),
            },
        },
    )


def _parse_structured_bounty_items(
    source: RadarSource,
    payload: Any,
    limit: int,
    *,
    parser_name: str,
) -> list[Lead]:
    leads: list[Lead] = []
    seen_urls: set[str] = set()

    for item in _iter_structured_bounty_entries(payload):
        lead = _normalize_structured_bounty_item(source, item, parser_name=parser_name)
        if lead is None:
            continue
        if lead.url in seen_urls:
            continue
        seen_urls.add(lead.url)
        leads.append(lead)
        if len(leads) >= limit:
            break

    return leads


def _get_web_settings(settings: Mapping[str, Any]) -> Mapping[str, Any]:
    web_settings = settings.get("web", {})
    return web_settings if isinstance(web_settings, Mapping) else {}


def _get_web_proxy_config(settings: Mapping[str, Any]) -> dict[str, Any]:
    web_settings = _get_web_settings(settings)
    proxy = web_settings.get("proxy", {})
    if isinstance(proxy, Mapping):
        return dict(proxy)
    return {}


def _get_source_config_value(source: RadarSource, key: str, default: Any = None) -> Any:
    if key in source.raw_config:
        return source.raw_config.get(key)
    return default


def _get_source_bool(source: RadarSource, key: str, default: bool) -> bool:
    value = _get_source_config_value(source, key, default)
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "on"}
    return bool(value)


def _get_source_int(source: RadarSource, key: str, default: int) -> int:
    value = _get_source_config_value(source, key, default)
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _is_html_source(source: RadarSource) -> bool:
    parser_type = (source.parser_type or source.source_type or source.source_kind).strip().lower()
    return parser_type in _GENERIC_HTML_TYPES


def _select_browser_profile(source: RadarSource, settings: Mapping[str, Any]) -> dict[str, str]:
    web_settings = _get_web_settings(settings)
    profiles = web_settings.get("browser_profiles", [])
    normalized_profiles = [dict(profile) for profile in profiles if isinstance(profile, Mapping)]
    if not normalized_profiles:
        normalized_profiles = [
            {
                "id": "chrome_windows",
                "user_agent": (
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/137.0.0.0 Safari/537.36"
                ),
                "accept_language": "en-US,en;q=0.9",
            }
        ]

    selector = source.id or source.url or source.display_title
    index = sum(ord(char) for char in selector) % len(normalized_profiles)
    return normalized_profiles[index]


def _get_effective_user_agent(source: RadarSource, settings: Mapping[str, Any]) -> str:
    if _is_reddit_source(source):
        web_settings = _get_web_settings(settings)
        return str(
            web_settings.get("reddit_user_agent", "RadarBot/0.1 freelance-lead-monitor contact:local")
            or "RadarBot/0.1 freelance-lead-monitor contact:local"
        ).strip()
    profile = _select_browser_profile(source, settings)
    return str(profile.get("user_agent", "")).strip()


def _build_navigation_headers(
    source: RadarSource,
    settings: Mapping[str, Any],
    *,
    headers: Mapping[str, str] | None = None,
    referer: str = "",
) -> dict[str, str]:
    profile = _select_browser_profile(source, settings)
    request_headers = {
        "User-Agent": _get_effective_user_agent(source, settings),
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
        "Accept-Language": str(profile.get("accept_language", "en-US,en;q=0.9")),
        "Accept-Encoding": "gzip, deflate, br" if brotli is not None else "gzip, deflate",
        "Connection": "keep-alive",
        "Upgrade-Insecure-Requests": "1",
        "Sec-Fetch-Site": "same-origin" if referer else "none",
        "Sec-Fetch-Mode": "navigate",
        "Sec-Fetch-User": "?1",
        "Sec-Fetch-Dest": "document",
    }
    if referer:
        request_headers["Referer"] = referer
    if headers:
        request_headers.update({str(key): str(value) for key, value in headers.items()})
    return request_headers


def _get_retry_attempts(settings: Mapping[str, Any], source: RadarSource | None = None) -> int:
    web_settings = _get_web_settings(settings)
    default_attempts = max(1, int(web_settings.get("retry_attempts", settings.get("web_retry_attempts", 3)) or 3))
    if source is None:
        return default_attempts
    return max(1, _get_source_int(source, "max_retries", default_attempts))


def _get_request_timeout(settings: Mapping[str, Any]) -> int:
    web_settings = _get_web_settings(settings)
    return int(web_settings.get("request_timeout_seconds", settings.get("request_timeout_seconds", 20)) or 20)


def _get_request_delay_range(source: RadarSource, settings: Mapping[str, Any]) -> tuple[float, float]:
    web_settings = _get_web_settings(settings)
    default_range = web_settings.get("default_request_delay_range", [1.5, 5.0])

    if "request_delay_seconds" in source.raw_config:
        try:
            value = float(source.raw_config.get("request_delay_seconds"))
            return (max(0.0, value), max(0.0, value))
        except (TypeError, ValueError):
            pass

    if "request_delay_range" in source.raw_config:
        raw_value = source.raw_config.get("request_delay_range")
        if isinstance(raw_value, (list, tuple)) and len(raw_value) >= 2:
            try:
                start = float(raw_value[0])
                end = float(raw_value[1])
                return (max(0.0, min(start, end)), max(0.0, max(start, end)))
            except (TypeError, ValueError):
                pass
        if isinstance(raw_value, str) and "-" in raw_value:
            left, right = raw_value.split("-", 1)
            try:
                start = float(left.strip())
                end = float(right.strip())
                return (max(0.0, min(start, end)), max(0.0, max(start, end)))
            except ValueError:
                pass

    if isinstance(default_range, (list, tuple)) and len(default_range) >= 2:
        try:
            start = float(default_range[0])
            end = float(default_range[1])
            return (max(0.0, min(start, end)), max(0.0, max(start, end)))
        except (TypeError, ValueError):
            pass

    return (1.5, 5.0)


def _should_use_warmup(source: RadarSource, settings: Mapping[str, Any]) -> bool:
    web_settings = _get_web_settings(settings)
    default_value = bool(web_settings.get("default_use_warmup", True)) if _is_html_source(source) else False
    return _get_source_bool(source, "use_warmup", default_value)


def _allow_curl_cffi_fallback(source: RadarSource, settings: Mapping[str, Any]) -> bool:
    web_settings = _get_web_settings(settings)
    default_value = bool(web_settings.get("default_allow_curl_cffi_fallback", False))
    return _get_source_bool(source, "allow_curl_cffi_fallback", default_value)


def _build_requests_session(
    source: RadarSource,
    settings: Mapping[str, Any],
    *,
    headers: Mapping[str, str] | None = None,
    use_proxy: bool = True,
) -> requests.Session:
    session = requests.Session()
    session.trust_env = False
    session.headers.update(_build_navigation_headers(source, settings, headers=headers))
    session.headers["Connection"] = "keep-alive"
    proxy_config = _get_web_proxy_config(settings)
    if use_proxy and proxy_config.get("enabled") and proxy_config.get("proxy_url"):
        session.proxies.update(dict(proxy_config.get("requests_proxies", {})))
    return session


def _build_curl_cffi_session(
    source: RadarSource,
    settings: Mapping[str, Any],
    *,
    headers: Mapping[str, str] | None = None,
) -> Any | None:
    if curl_cffi_requests is None:
        return None

    session = curl_cffi_requests.Session()
    session.headers.update(_build_navigation_headers(source, settings, headers=headers))
    proxy_config = _get_web_proxy_config(settings)
    if proxy_config.get("enabled") and proxy_config.get("proxy_url"):
        session.proxies.update(dict(proxy_config.get("requests_proxies", {})))
    return session


def _randomized_backoff(attempt: int) -> float:
    return min(12.0, float(attempt) + random.uniform(0.4, 1.2))


def _get_reddit_source_delay_seconds(settings: Mapping[str, Any]) -> float:
    web_settings = _get_web_settings(settings)
    try:
        return max(
            0.0,
            float(web_settings.get("reddit_source_delay_seconds", _DEFAULT_REDDIT_SOURCE_DELAY_SECONDS) or 0),
        )
    except (TypeError, ValueError):
        return float(_DEFAULT_REDDIT_SOURCE_DELAY_SECONDS)


def _respect_reddit_source_delay(source: RadarSource, settings: Mapping[str, Any]) -> None:
    global _LAST_REDDIT_SOURCE_AT
    if not _is_reddit_source(source):
        return
    delay_seconds = _get_reddit_source_delay_seconds(settings)
    if delay_seconds <= 0:
        return
    now = time.monotonic()
    if _LAST_REDDIT_SOURCE_AT is not None:
        wait_seconds = (_LAST_REDDIT_SOURCE_AT + delay_seconds) - now
        if wait_seconds > 0:
            time.sleep(wait_seconds)
    _LAST_REDDIT_SOURCE_AT = time.monotonic()


def _respect_domain_delay(url: str, delay_range: tuple[float, float]) -> None:
    domain = parse.urlsplit(url).netloc.lower()
    if not domain:
        return

    delay_floor, delay_ceiling = delay_range
    target_delay = delay_floor if delay_floor == delay_ceiling else random.uniform(delay_floor, delay_ceiling)
    now = time.monotonic()
    last_request_at = _DOMAIN_LAST_REQUEST_AT.get(domain)
    if last_request_at is not None:
        wait_seconds = (last_request_at + target_delay) - now
        if wait_seconds > 0:
            time.sleep(wait_seconds)
    _DOMAIN_LAST_REQUEST_AT[domain] = time.monotonic()


def _classify_request_exception(exc: Exception) -> str:
    if isinstance(exc, requests.exceptions.Timeout):
        return "timeout"
    if isinstance(exc, requests.exceptions.ProxyError):
        return "network_error"
    if isinstance(exc, requests.exceptions.ConnectionError):
        return "network_error"
    return "network_error"


def _extract_error_type(error_code: str) -> str:
    code = str(error_code or "")
    if code == "anti_bot_or_login_required":
        return "anti_bot_or_login_required"
    if code == "unexpected_html_response":
        return "unexpected_html_response"
    if code == "parser_shape_mismatch":
        return "parser_shape_mismatch"
    if code == "api_requires_token":
        return "api_requires_token"
    if code == "bad_endpoint":
        return "bad_endpoint"
    if code == "rate_limited":
        return "rate_limited"
    if code == "login_required":
        return "login_required"
    if code == "timeout":
        return "timeout"
    if code == "network_error":
        return "network_error"
    if code == "unsupported_parser":
        return "unsupported_parser"
    return code or ""


def _build_conditional_request_headers(source: RadarSource) -> dict[str, str]:
    if not _is_reddit_source(source):
        return {}
    _, source_state = _get_runtime_bucket("http_cache", source)
    headers: dict[str, str] = {}
    etag = str(source_state.get("etag", "") or "").strip()
    last_modified = str(source_state.get("last_modified", "") or "").strip()
    if etag:
        headers["If-None-Match"] = etag
    if last_modified:
        headers["If-Modified-Since"] = last_modified
    return headers


def _persist_conditional_response_headers(source: RadarSource, response_headers: Mapping[str, Any]) -> None:
    if not _is_reddit_source(source):
        return
    state, source_state = _get_runtime_bucket("http_cache", source)
    etag = str(response_headers.get("ETag", "") or "").strip()
    last_modified = str(response_headers.get("Last-Modified", "") or "").strip()
    if etag:
        source_state["etag"] = etag
    if last_modified:
        source_state["last_modified"] = last_modified
    _save_runtime_state(state)


def _http_get(
    url: str,
    source: RadarSource,
    settings: Mapping[str, Any],
    *,
    headers: Mapping[str, str] | None = None,
) -> FetchResult:
    timeout = _get_request_timeout(settings)
    attempts = _get_retry_attempts(settings, source)
    delay_range = _get_request_delay_range(source, settings)
    use_warmup = _should_use_warmup(source, settings)
    allow_fallback = _allow_curl_cffi_fallback(source, settings)
    diagnostics = FetchDiagnostics(
        use_warmup=use_warmup,
        allow_curl_cffi_fallback=allow_fallback,
        request_method="GET",
        request_url=url,
    )
    conditional_headers = _build_conditional_request_headers(source)
    preview_headers = _build_navigation_headers(
        source,
        settings,
        headers={**dict(headers or {}), **conditional_headers},
    )
    diagnostics.request_headers = dict(preview_headers)
    diagnostics.request_user_agent = preview_headers.get("User-Agent", "")
    diagnostics.if_none_match_sent = "If-None-Match" in preview_headers
    diagnostics.if_modified_since_sent = "If-Modified-Since" in preview_headers
    active_cooldown_until = _get_active_rate_limit_cooldown(source)
    if active_cooldown_until:
        diagnostics.error_type = "rate_limited"
        diagnostics.recommendation = "keep_active_test"
        diagnostics.soft_failure = True
        diagnostics.cooldown_until = active_cooldown_until
        diagnostics.skipped_due_to_cooldown = True
        diagnostics.consecutive_rate_limited = _get_consecutive_rate_limit_count(source)
        raise CollectionError("rate_limited", diagnostics=diagnostics.as_dict())

    with _build_requests_session(source, settings, headers=headers, use_proxy=True) as session:
        referer = ""
        if use_warmup:
            warmup_url = _get_source_config_value(source, "warmup_url", "") or _homepage_url_for(url)
            _respect_domain_delay(warmup_url, delay_range)
            warmup_headers = _build_navigation_headers(source, settings, headers=headers)
            warmup_response = _request_with_retries(
                session,
                warmup_url,
                timeout=timeout,
                attempts=1,
                headers=warmup_headers,
            )
            diagnostics.requests_status_code = warmup_response.status_code
            diagnostics.cookies_received = bool(session.cookies)
            if warmup_response.status_code == 429:
                diagnostics.error_type = "rate_limited"
                diagnostics.recommendation = "keep_active_test"
                diagnostics.soft_failure = True
                diagnostics.cooldown_until = _apply_rate_limit_cooldown(
                    source,
                    warmup_response.headers.get("Retry-After"),
                )
                raise CollectionError("rate_limited", diagnostics=diagnostics.as_dict())
            if warmup_response.status_code == 403:
                if allow_fallback:
                    fallback_result = _curl_cffi_get(
                        url,
                        source,
                        settings,
                        headers=headers,
                        referer="",
                        timeout=timeout,
                        fallback_reason="warmup_403",
                    )
                    diagnostics.fallback_used = True
                    diagnostics.fallback_reason = fallback_result.diagnostics.fallback_reason or "warmup_403"
                    diagnostics.curl_cffi_status_code = fallback_result.diagnostics.curl_cffi_status_code
                    diagnostics.curl_cffi_error_type = fallback_result.diagnostics.curl_cffi_error_type
                    diagnostics.transport_used = fallback_result.diagnostics.transport_used
                    diagnostics.cookies_received = (
                        diagnostics.cookies_received or fallback_result.diagnostics.cookies_received
                    )
                    if fallback_result.diagnostics.error_type:
                        diagnostics.error_type = fallback_result.diagnostics.error_type
                        diagnostics.recommendation = fallback_result.diagnostics.recommendation
                        raise CollectionError(diagnostics.error_type, diagnostics=diagnostics.as_dict())
                    diagnostics.recommendation = fallback_result.diagnostics.recommendation
                    return FetchResult(
                        text=fallback_result.text,
                        content_type=fallback_result.content_type,
                        diagnostics=diagnostics,
                    )
                diagnostics.error_type = "anti_bot_or_login_required"
                diagnostics.recommendation = "curl_cffi_candidate"
                raise CollectionError("anti_bot_or_login_required", diagnostics=diagnostics.as_dict())
            warmup_content_type = str(warmup_response.headers.get("Content-Type", "")).split(";", 1)[0].strip()
            if _is_login_page(warmup_response.url, warmup_response.text, warmup_content_type):
                diagnostics.error_type = "login_required"
                diagnostics.recommendation = "manual_later"
                raise CollectionError("login_required", diagnostics=diagnostics.as_dict())
            if 400 <= warmup_response.status_code:
                diagnostics.error_type = f"http_{warmup_response.status_code}"
                diagnostics.recommendation = "manual_later"
                raise CollectionError(f"http_{warmup_response.status_code}", diagnostics=diagnostics.as_dict())
            diagnostics.warmup_ok = True
            diagnostics.cookies_received = bool(session.cookies)
            referer = warmup_url

        request_headers = _build_navigation_headers(
            source,
            settings,
            headers={**dict(headers or {}), **conditional_headers},
            referer=referer,
        )
        diagnostics.request_headers = dict(request_headers)
        diagnostics.request_user_agent = request_headers.get("User-Agent", "")
        diagnostics.request_started_at = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
        request_started = time.monotonic()
        _respect_reddit_source_delay(source, settings)
        _respect_domain_delay(url, delay_range)
        try:
            response = _request_with_retries(
                session,
                url,
                timeout=timeout,
                attempts=attempts,
                headers=request_headers,
            )
        except requests.exceptions.RequestException as exc:
            diagnostics.request_elapsed_ms = int((time.monotonic() - request_started) * 1000)
            diagnostics.error_type = _classify_request_exception(exc)
            diagnostics.recommendation = "manual_later"
            raise CollectionError(diagnostics.error_type, diagnostics=diagnostics.as_dict()) from exc

        diagnostics.requests_status_code = response.status_code
        diagnostics.cookies_received = diagnostics.cookies_received or bool(session.cookies)
        diagnostics.request_elapsed_ms = int((time.monotonic() - request_started) * 1000)
        content_type = response.headers.get("Content-Type", "").split(";", 1)[0].strip()
        diagnostics.response_content_type = content_type
        if response.status_code == 304:
            diagnostics.not_modified = True
            diagnostics.recommendation = "keep"
            _reset_rate_limit_state(source)
            return FetchResult(text="", content_type=content_type, diagnostics=diagnostics)
        if _is_login_page(response.url, response.text, content_type):
            diagnostics.error_type = "login_required"
            diagnostics.recommendation = "manual_later"
            raise CollectionError("login_required", diagnostics=diagnostics.as_dict())

        if response.status_code == 403 and allow_fallback:
            fallback_result = _curl_cffi_get(
                url,
                source,
                settings,
                headers=headers,
                referer=referer,
                timeout=timeout,
                fallback_reason="target_403",
            )
            diagnostics.fallback_used = True
            diagnostics.fallback_reason = fallback_result.diagnostics.fallback_reason or "target_403"
            diagnostics.curl_cffi_status_code = fallback_result.diagnostics.curl_cffi_status_code
            diagnostics.curl_cffi_error_type = fallback_result.diagnostics.curl_cffi_error_type
            diagnostics.transport_used = fallback_result.diagnostics.transport_used
            diagnostics.cookies_received = diagnostics.cookies_received or fallback_result.diagnostics.cookies_received
            if fallback_result.diagnostics.error_type:
                diagnostics.error_type = fallback_result.diagnostics.error_type
                diagnostics.recommendation = fallback_result.diagnostics.recommendation
                raise CollectionError(diagnostics.error_type, diagnostics=diagnostics.as_dict())
            diagnostics.recommendation = fallback_result.diagnostics.recommendation
            return FetchResult(
                text=fallback_result.text,
                content_type=fallback_result.content_type,
                diagnostics=diagnostics,
            )

        if response.status_code == 403:
            diagnostics.error_type = "anti_bot_or_login_required"
            diagnostics.recommendation = "curl_cffi_candidate"
            raise CollectionError("anti_bot_or_login_required", diagnostics=diagnostics.as_dict())
        if response.status_code == 429:
            diagnostics.error_type = "rate_limited"
            diagnostics.recommendation = "keep_active_test"
            diagnostics.soft_failure = True
            diagnostics.cooldown_until = _apply_rate_limit_cooldown(
                source,
                response.headers.get("Retry-After"),
            )
            diagnostics.consecutive_rate_limited = _get_consecutive_rate_limit_count(source)
            raise CollectionError("rate_limited", diagnostics=diagnostics.as_dict())
        if 400 <= response.status_code:
            diagnostics.error_type = f"http_{response.status_code}"
            diagnostics.recommendation = "manual_later"
            raise CollectionError(f"http_{response.status_code}", diagnostics=diagnostics.as_dict())

        response.encoding = response.encoding or response.apparent_encoding or "utf-8"
        _reset_rate_limit_state(source)
        _persist_conditional_response_headers(source, response.headers)
        diagnostics.recommendation = "keep"
        return FetchResult(text=response.text, content_type=content_type, diagnostics=diagnostics)


def _homepage_url_for(url: str) -> str:
    parts = parse.urlsplit(url)
    if not parts.scheme or not parts.netloc:
        return url
    return parse.urlunsplit((parts.scheme, parts.netloc, "/", "", ""))


def _request_with_retries(
    session: requests.Session,
    url: str,
    *,
    timeout: int,
    attempts: int,
    headers: Mapping[str, str],
) -> requests.Response:
    last_exception: Exception | None = None
    for attempt in range(1, attempts + 1):
        try:
            response = session.get(url, timeout=timeout, allow_redirects=True, headers=dict(headers))
        except _RETRYABLE_NETWORK_ERRORS as exc:
            last_exception = exc
            if attempt >= attempts:
                raise
            time.sleep(_randomized_backoff(attempt))
            continue

        return response

    if last_exception is not None:
        raise last_exception
    raise requests.exceptions.RequestException("request_failed_without_response")


def _looks_like_html(body: str, content_type: str = "") -> bool:
    normalized_content_type = str(content_type or "").casefold()
    if "html" in normalized_content_type or "xhtml" in normalized_content_type:
        return True
    prefix = str(body or "").lstrip().casefold()[:256]
    return prefix.startswith("<!doctype html") or prefix.startswith("<html") or "<head" in prefix or "<body" in prefix


def _is_login_page(url: str, body: str, content_type: str = "") -> bool:
    normalized_url = str(url or "").lower()
    if any(hint in normalized_url for hint in _LOGIN_URL_HINTS):
        return True

    if not _looks_like_html(body, content_type):
        return False

    lowered_body = str(body or "").lower()
    if any(hint in lowered_body for hint in _LOGIN_BODY_HINTS):
        return True
    if "type=\"password\"" in lowered_body or "name=\"password\"" in lowered_body:
        return True
    return False


def _classify_curl_exception(exc: Exception) -> str:
    class_name = exc.__class__.__name__
    if "Timeout" in class_name:
        return "timeout"
    if any(token in class_name for token in _TRANSIENT_CURL_ERRORS):
        return "network_error"
    return "network_error"


def _curl_cffi_get(
    url: str,
    source: RadarSource,
    settings: Mapping[str, Any],
    *,
    headers: Mapping[str, str] | None = None,
    referer: str = "",
    timeout: int,
    fallback_reason: str = "",
) -> FetchResult:
    diagnostics = FetchDiagnostics(
        use_warmup=_should_use_warmup(source, settings),
        allow_curl_cffi_fallback=_allow_curl_cffi_fallback(source, settings),
        warmup_ok=bool(referer),
        transport_used="curl_cffi",
        fallback_used=True,
        fallback_reason=fallback_reason,
    )
    session = _build_curl_cffi_session(source, settings, headers=headers)
    if session is None:
        diagnostics.error_type = "anti_bot_or_login_required"
        diagnostics.curl_cffi_error_type = "curl_cffi_unavailable"
        diagnostics.recommendation = "manual_later"
        return FetchResult("", "", diagnostics)

    request_headers = _build_navigation_headers(source, settings, headers=headers, referer=referer)
    diagnostics.request_headers = dict(request_headers)
    diagnostics.request_user_agent = request_headers.get("User-Agent", "")
    diagnostics.if_none_match_sent = "If-None-Match" in request_headers
    diagnostics.if_modified_since_sent = "If-Modified-Since" in request_headers
    diagnostics.request_started_at = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    request_started = time.monotonic()
    try:
        response = session.get(
            url,
            timeout=timeout,
            allow_redirects=True,
            headers=request_headers,
            referer=referer or None,
            impersonate="chrome",
            default_headers=True,
        )
    except Exception as exc:
        diagnostics.curl_cffi_error_type = _classify_curl_exception(exc)
        diagnostics.error_type = diagnostics.curl_cffi_error_type
        diagnostics.recommendation = "manual_later"
        return FetchResult("", "", diagnostics)
    finally:
        try:
            session.close()
        except Exception:
            pass

    diagnostics.curl_cffi_status_code = int(getattr(response, "status_code", 0) or 0)
    diagnostics.cookies_received = bool(getattr(session, "cookies", None))
    diagnostics.request_elapsed_ms = int((time.monotonic() - request_started) * 1000)
    content_type = str(response.headers.get("Content-Type", "")).split(";", 1)[0].strip()
    diagnostics.response_content_type = content_type
    if response.status_code == 304:
        diagnostics.not_modified = True
        diagnostics.recommendation = "keep"
        _reset_rate_limit_state(source)
        return FetchResult("", content_type, diagnostics)
    if _is_login_page(getattr(response, "url", ""), getattr(response, "text", ""), content_type):
        diagnostics.error_type = "login_required"
        diagnostics.recommendation = "manual_later"
        return FetchResult("", "", diagnostics)
    if response.status_code == 403:
        diagnostics.error_type = "anti_bot_or_login_required"
        diagnostics.recommendation = "manual_later"
        return FetchResult("", "", diagnostics)
    if response.status_code == 429:
        diagnostics.error_type = "rate_limited"
        diagnostics.recommendation = "keep_active_test"
        diagnostics.soft_failure = True
        diagnostics.cooldown_until = _apply_rate_limit_cooldown(
            source,
            response.headers.get("Retry-After"),
        )
        diagnostics.consecutive_rate_limited = _get_consecutive_rate_limit_count(source)
        return FetchResult("", "", diagnostics)
    if response.status_code >= 400:
        diagnostics.error_type = f"http_{response.status_code}"
        diagnostics.recommendation = "manual_later"
        return FetchResult("", "", diagnostics)

    _reset_rate_limit_state(source)
    _persist_conditional_response_headers(source, response.headers)
    diagnostics.recommendation = "keep"
    return FetchResult(str(response.text), content_type, diagnostics)


def _extract_ip_from_payload(payload: Any) -> str:
    if isinstance(payload, dict):
        candidates = [
            payload.get("ip"),
            payload.get("origin"),
            payload.get("query"),
        ]
        for candidate in candidates:
            if isinstance(candidate, str) and candidate.strip():
                return candidate.split(",", 1)[0].strip()
    return ""


def _build_diagnostic_source(url: str) -> RadarSource:
    return RadarSource(id="proxy_check", source_kind="web", source_type="generic_cards", parser_type="generic_cards", url=url)


def _fetch_ip_with_requests(
    settings: Mapping[str, Any],
    *,
    use_proxy: bool,
) -> dict[str, Any]:
    timeout = _get_request_timeout(settings)
    result = {"ok": False, "ip": "", "endpoint": "", "error": ""}
    probe_source = _build_diagnostic_source(_IP_CHECK_ENDPOINTS[0])
    with _build_requests_session(probe_source, settings, use_proxy=use_proxy) as session:
        for endpoint in _IP_CHECK_ENDPOINTS:
            try:
                response = session.get(endpoint, timeout=timeout, allow_redirects=True)
                response.raise_for_status()
                payload = response.json()
                ip_address = _extract_ip_from_payload(payload)
                if ip_address:
                    result.update({"ok": True, "ip": ip_address, "endpoint": endpoint, "error": ""})
                    return result
            except requests.exceptions.RequestException as exc:
                result.update({"ok": False, "error": _classify_request_exception(exc), "endpoint": endpoint})
            except ValueError as exc:
                result.update({"ok": False, "error": f"parse_error:{exc.__class__.__name__}", "endpoint": endpoint})
    return result


def _fetch_ip_with_httpx(
    settings: Mapping[str, Any],
    *,
    use_proxy: bool,
) -> dict[str, Any]:
    proxy_config = _get_web_proxy_config(settings)
    proxy_url = proxy_config.get("proxy_url") if use_proxy and proxy_config.get("enabled") else None
    timeout = _get_request_timeout(settings)
    result = {"ok": False, "ip": "", "endpoint": "", "error": ""}
    try:
        probe_source = _build_diagnostic_source(_IP_CHECK_ENDPOINTS[0])
        with httpx.Client(
            trust_env=False,
            proxy=proxy_url,
            timeout=timeout,
            follow_redirects=True,
            headers=_build_navigation_headers(probe_source, settings),
        ) as client:
            for endpoint in _IP_CHECK_ENDPOINTS:
                try:
                    response = client.get(endpoint)
                    response.raise_for_status()
                    payload = response.json()
                    ip_address = _extract_ip_from_payload(payload)
                    if ip_address:
                        result.update({"ok": True, "ip": ip_address, "endpoint": endpoint, "error": ""})
                        return result
                except httpx.TimeoutException:
                    result.update({"ok": False, "error": "timeout", "endpoint": endpoint})
                except httpx.HTTPError as exc:
                    result.update({"ok": False, "error": f"network_error:{exc.__class__.__name__}", "endpoint": endpoint})
                except ValueError as exc:
                    result.update({"ok": False, "error": f"parse_error:{exc.__class__.__name__}", "endpoint": endpoint})
    except Exception as exc:
        details = str(exc).strip()
        suffix = f":{details}" if details else ""
        result.update({"ok": False, "error": f"client_error:{exc.__class__.__name__}{suffix}"})
    return result


def _import_telethon_client() -> tuple[Any, str]:
    try:
        from telethon import TelegramClient
    except ImportError as exc:
        return None, exc.__class__.__name__
    return TelegramClient, ""


def _build_telethon_proxy(proxy_config: Mapping[str, Any]) -> tuple[Any, str]:
    if not proxy_config.get("requested"):
        return None, ""
    if not proxy_config.get("enabled"):
        return None, "proxy_incomplete"
    if socks is None:
        return None, "pysocks_missing"

    proxy_type = _PROXY_TYPES.get(str(proxy_config.get("type", "")).lower())
    if proxy_type is None:
        return None, "proxy_type_unsupported"

    return (
        proxy_type,
        proxy_config.get("host"),
        int(proxy_config.get("port")),
        True,
        proxy_config.get("username") or None,
        proxy_config.get("password") or None,
    ), ""


async def _check_telethon_authorization(
    telegram_client_class: Any,
    telegram_settings: Mapping[str, Any],
    proxy: Any,
) -> dict[str, Any]:
    client = telegram_client_class(
        str(Path(telegram_settings["session_path"])),
        int(telegram_settings["api_id"]),
        str(telegram_settings["api_hash"]),
        proxy=proxy,
        connection_retries=1,
        request_retries=1,
        retry_delay=0,
        timeout=int(telegram_settings.get("request_timeout_seconds", 20)),
    )
    try:
        await client.connect()
        authorized = await client.is_user_authorized()
        return {
            "basic_connection_ok": bool(client.is_connected()),
            "authorized": authorized,
            "error_code": "" if authorized else "telegram_auth_failed",
        }
    finally:
        await client.disconnect()


async def _collect_telethon_messages(
    telegram_client_class: Any,
    telegram_settings: Mapping[str, Any],
    source: RadarSource,
    proxy: Any,
    limit: int,
) -> list[Lead]:
    reference = _source_reference(source)
    if not reference:
        raise CollectionError("parse_error", "telegram reference missing")

    client = telegram_client_class(
        str(Path(telegram_settings["session_path"])),
        int(telegram_settings["api_id"]),
        str(telegram_settings["api_hash"]),
        proxy=proxy,
        connection_retries=1,
        request_retries=1,
        retry_delay=0,
        timeout=int(telegram_settings.get("request_timeout_seconds", 20)),
    )
    leads: list[Lead] = []
    try:
        await client.connect()
        if not await client.is_user_authorized():
            raise CollectionError("telegram_auth_failed")

        entity = await client.get_input_entity(reference)
        async for message in client.iter_messages(entity, limit=limit):
            text = _normalize_spaces(getattr(message, "message", "") or getattr(message, "raw_text", ""))
            if not text:
                continue

            published_at = _coerce_datetime(getattr(message, "date", None))
            message_url = f"https://t.me/{reference}/{message.id}" if getattr(message, "id", None) else source.url
            leads.append(
                _lead_from_payload(
                    source,
                    {
                        "title": _derive_title(text, source.display_title),
                        "text": text,
                        "url": message_url,
                        "author": source.display_title,
                        "published_at": published_at.isoformat() if published_at else None,
                        "raw_payload": {
                            "message_id": getattr(message, "id", None),
                            "views": getattr(message, "views", None),
                            "forwards": getattr(message, "forwards", None),
                            "via": "telethon",
                        },
                    },
                )
            )
    finally:
        await client.disconnect()

    return leads


def get_telegram_diagnostics(settings: Mapping[str, Any]) -> dict[str, Any]:
    telegram = dict(settings.get("telegram", {}))
    proxy_config = dict(telegram.get("proxy", {}))
    report = {
        "use_telethon": bool(telegram.get("use_telethon", False)),
        "public_fallback": bool(telegram.get("public_fallback", False)),
        "session_path": str(telegram.get("session_path", "")),
        "session_exists": bool(telegram.get("session_exists", False)),
        "account_json_path": str(telegram.get("account_json_path", "")),
        "account_json_exists": bool(telegram.get("account_json_exists", False)),
        "credentials_loaded": bool(telegram.get("credentials_loaded", False)),
        "proxy_requested": bool(proxy_config.get("requested", False)),
        "proxy_configured": bool(proxy_config.get("enabled", False)),
        "proxy_type": str(proxy_config.get("type", "")),
        "proxy_has_auth": bool(proxy_config.get("has_auth", False)),
        "telethon_available": False,
        "basic_connection_ok": False,
        "authorized": None,
        "error_code": "",
        "result": "disabled",
    }

    if not report["use_telethon"]:
        report["result"] = "fallback_only" if report["public_fallback"] else "disabled"
        return report

    if not report["session_exists"]:
        report["error_code"] = "session_missing"
        report["result"] = "fallback_only" if report["public_fallback"] else "blocked"
        return report

    if not report["account_json_exists"]:
        report["error_code"] = "account_json_missing"
        report["result"] = "fallback_only" if report["public_fallback"] else "blocked"
        return report

    if not report["credentials_loaded"]:
        report["error_code"] = str(telegram.get("account_error", "") or "account_credentials_missing")
        report["result"] = "fallback_only" if report["public_fallback"] else "blocked"
        return report

    proxy, proxy_error = _build_telethon_proxy(proxy_config)
    if proxy_error:
        report["error_code"] = proxy_error
        report["result"] = "fallback_only" if report["public_fallback"] else "blocked"
        return report

    telegram_client_class, import_error = _import_telethon_client()
    if telegram_client_class is None:
        report["error_code"] = f"telethon_import_failed:{import_error}"
        report["result"] = "fallback_only" if report["public_fallback"] else "blocked"
        return report

    report["telethon_available"] = True

    try:
        outcome = asyncio.run(
            asyncio.wait_for(
                _check_telethon_authorization(telegram_client_class, telegram, proxy),
                timeout=int(telegram.get("request_timeout_seconds", 20)) + 5,
            )
        )
    except Exception as exc:
        report["error_code"] = f"telethon_connect_failed:{exc.__class__.__name__}"
        report["result"] = "fallback_only" if report["public_fallback"] else "blocked"
        return report

    report["basic_connection_ok"] = bool(outcome["basic_connection_ok"])
    report["authorized"] = bool(outcome["authorized"])
    report["error_code"] = outcome["error_code"]
    if report["authorized"]:
        report["result"] = "ready"
    else:
        report["result"] = "fallback_only" if report["public_fallback"] else "blocked"
    return report


def get_proxy_diagnostics(settings: Mapping[str, Any]) -> dict[str, Any]:
    proxy_config = _get_web_proxy_config(settings)
    requests_direct = _fetch_ip_with_requests(settings, use_proxy=False)
    requests_proxy = (
        _fetch_ip_with_requests(settings, use_proxy=True)
        if proxy_config.get("enabled")
        else {"ok": False, "ip": "", "endpoint": "", "error": "proxy_disabled"}
    )
    httpx_proxy = (
        _fetch_ip_with_httpx(settings, use_proxy=True)
        if proxy_config.get("enabled")
        else {"ok": False, "ip": "", "endpoint": "", "error": "proxy_disabled"}
    )

    return {
        "proxy_requested": bool(proxy_config.get("requested", False)),
        "proxy_enabled": bool(proxy_config.get("enabled", False)),
        "proxy_source": str(proxy_config.get("source", "none") or "none"),
        "proxy_type": str(proxy_config.get("type", "") or ""),
        "proxy_url_masked": str(proxy_config.get("proxy_url_masked", "") or ""),
        "http_proxy_loaded": str(proxy_config.get("http_proxy_masked", "") or ""),
        "https_proxy_loaded": str(proxy_config.get("https_proxy_masked", "") or ""),
        "requests_proxies_configured": bool(proxy_config.get("requests_proxies")),
        "requests_direct": requests_direct,
        "requests_proxy": requests_proxy,
        "httpx_proxy": httpx_proxy,
        "outbound_ip_direct": requests_direct.get("ip", ""),
        "outbound_ip_proxy": requests_proxy.get("ip", ""),
        "requests_uses_proxy": bool(requests_proxy.get("ok")),
        "httpx_uses_proxy": bool(httpx_proxy.get("ok")),
    }


def _parse_public_telegram_messages(source: RadarSource, html_text: str, limit: int) -> list[Lead]:
    block_pattern = re.compile(
        r'<div class="tgme_widget_message_bubble[^"]*">(?P<body>.*?)'
        r'<a class="tgme_widget_message_date" href="(?P<url>[^"]+)"><time datetime="(?P<dt>[^"]+)"',
        re.S,
    )
    text_pattern = re.compile(r'<div class="tgme_widget_message_text[^"]*"[^>]*>(?P<text>.*?)</div>', re.S)
    author_pattern = re.compile(r'tgme_widget_message_owner_name"[^>]*><span[^>]*>(?P<author>.*?)</span>', re.S)
    results: list[Lead] = []

    for match in block_pattern.finditer(html_text):
        text_match = text_pattern.search(match.group("body"))
        if not text_match:
            continue

        text = _strip_html(text_match.group("text"))
        if not text:
            continue

        author_match = author_pattern.search(match.group("body"))
        author = _strip_html(author_match.group("author")) if author_match else source.display_title
        message_url = parse.urljoin("https://t.me", html.unescape(match.group("url")))
        published_at = _coerce_datetime(html.unescape(match.group("dt")))
        results.append(
            _lead_from_payload(
                source,
                {
                    "title": _derive_title(text, source.display_title),
                    "text": text,
                    "url": message_url,
                    "author": author or source.display_title,
                    "published_at": published_at.isoformat() if published_at else None,
                    "raw_payload": {"via": "telegram_public"},
                },
            )
        )
        if len(results) >= limit:
            break

    if not results:
        raise CollectionError("empty_result")
    return results


def _collect_telegram_public_source(source: RadarSource, settings: Mapping[str, Any]) -> CollectionOutcome:
    public_url = _build_public_telegram_url(source)
    if not public_url:
        raise CollectionError("parse_error", "public telegram url missing")

    fetch_result = _http_get(public_url, source, settings)
    try:
        leads = _parse_public_telegram_messages(source, fetch_result.text, _resolve_collect_limit(source, settings))
        leads, date_diagnostics = _filter_leads_for_lookback(leads, settings, source)
    except CollectionError as exc:
        raise CollectionError(exc.code, diagnostics=fetch_result.diagnostics.as_dict()) from exc
    return CollectionOutcome(
        leads=leads,
        diagnostics={
            **fetch_result.diagnostics.as_dict(),
            **date_diagnostics,
        },
    )


def _collect_telegram_source(source: RadarSource, settings: Mapping[str, Any]) -> CollectionOutcome:
    telegram = dict(settings.get("telegram", {}))
    limit = min(int(telegram.get("history_limit", 80) or 80), _resolve_collect_limit(source, settings, 50))
    diagnostics = get_telegram_diagnostics(settings)

    if diagnostics["result"] == "ready":
        proxy, proxy_error = _build_telethon_proxy(dict(telegram.get("proxy", {})))
        if proxy_error:
            raise CollectionError(proxy_error)
        telegram_client_class, import_error = _import_telethon_client()
        if telegram_client_class is None:
            raise CollectionError(f"telethon_import_failed:{import_error}")
        try:
            leads = asyncio.run(
                asyncio.wait_for(
                    _collect_telethon_messages(telegram_client_class, telegram, source, proxy, limit),
                    timeout=int(telegram.get("request_timeout_seconds", 20)) + 10,
                )
            )
            leads, date_diagnostics = _filter_leads_for_lookback(leads, settings, source)
            return CollectionOutcome(
                leads=leads,
                diagnostics=date_diagnostics,
            )
        except CollectionError:
            raise
        except Exception as exc:
            if telegram.get("public_fallback"):
                return _collect_telegram_public_source(source, settings)
            raise CollectionError(f"telethon_collect_failed:{exc.__class__.__name__}") from exc

    if telegram.get("public_fallback"):
        return _collect_telegram_public_source(source, settings)
    raise CollectionError(diagnostics.get("error_code") or "telegram_unavailable")


def _collect_freelancer_api_source(source: RadarSource, settings: Mapping[str, Any]) -> CollectionOutcome:
    limit = _resolve_collect_limit(source, settings, 20)
    query_params = {"limit": limit}
    if source.query:
        query_params["query"] = source.query

    url_parts = list(parse.urlparse(source.url))
    existing_params = dict(parse.parse_qsl(url_parts[4], keep_blank_values=True))
    existing_params.update({key: str(value) for key, value in query_params.items() if value is not None})
    url_parts[4] = parse.urlencode(existing_params)
    request_url = parse.urlunparse(url_parts)

    fetch_result = _http_get(request_url, source, settings, headers={"Accept": "application/json"})
    body = fetch_result.text
    try:
        payload = json.loads(body)
    except json.JSONDecodeError as exc:
        raise CollectionError("parse_error", diagnostics=fetch_result.diagnostics.as_dict()) from exc

    projects = payload.get("result", {}).get("projects", []) if isinstance(payload, dict) else []
    if not isinstance(projects, list):
        raise CollectionError("parse_error", diagnostics=fetch_result.diagnostics.as_dict())

    leads: list[Lead] = []
    for project in projects[:limit]:
        if not isinstance(project, dict):
            continue

        title = _normalize_spaces(str(project.get("title", "")))
        description = _normalize_spaces(
            str(project.get("preview_description") or project.get("description") or "")
        )
        if not title and not description:
            continue

        budget = project.get("budget") if isinstance(project.get("budget"), dict) else {}
        currency = project.get("currency") if isinstance(project.get("currency"), dict) else {}
        budget_text = ""
        budget_max = None
        if budget:
            sign = str(currency.get("sign", "$") or "$")
            minimum = budget.get("minimum")
            maximum = budget.get("maximum")
            if minimum is not None or maximum is not None:
                budget_text = f"{sign}{minimum or 0}-{sign}{maximum or 0}"
                try:
                    budget_max = float(maximum) if maximum is not None else None
                except (TypeError, ValueError):
                    budget_max = None

        published_at = _coerce_datetime(project.get("submitdate") or project.get("time_submitted"))
        seo_url = str(project.get("seo_url", "")).strip("/")
        leads.append(
            _lead_from_payload(
                source,
                {
                    "title": title or _derive_title(description, source.display_title),
                    "text": description or title,
                    "url": f"https://www.freelancer.com/projects/{seo_url}" if seo_url else source.url,
                    "author": "Freelancer.com",
                    "published_at": published_at.isoformat() if published_at else None,
                    "budget": budget_text,
                    "budget_usd_estimate": budget_max,
                    "raw_payload": {
                        "project_id": project.get("id"),
                        "type": project.get("type"),
                        "language": project.get("language"),
                        "seo_url": seo_url,
                        "via": "freelancer_api",
                    },
                },
            )
        )

    if not leads:
        raise CollectionError("empty_result", diagnostics=fetch_result.diagnostics.as_dict())
    return CollectionOutcome(leads=leads, diagnostics=fetch_result.diagnostics.as_dict())


def _collect_generic_html_source(source: RadarSource, settings: Mapping[str, Any]) -> CollectionOutcome:
    limit = _resolve_collect_limit(source, settings, 15)
    fetch_result = _http_get(source.url, source, settings)
    html_text = fetch_result.text
    anchor_pattern = re.compile(r'<a[^>]+href="(?P<href>[^"]+)"[^>]*>(?P<label>.*?)</a>', re.S | re.I)
    seen_urls: set[str] = set()
    leads: list[Lead] = []

    for match in anchor_pattern.finditer(html_text):
        label = _strip_html(match.group("label"))
        href = html.unescape(match.group("href"))
        if len(label) < 18 or href.startswith("#") or href.lower().startswith("javascript:"):
            continue

        absolute_url = parse.urljoin(source.url, href)
        if absolute_url in seen_urls:
            continue

        seen_urls.add(absolute_url)
        leads.append(
            _lead_from_payload(
                source,
                {
                    "title": label[:140],
                    "text": label,
                    "url": absolute_url,
                    "author": source.display_title,
                    "published_at": None,
                    "raw_payload": {"via": "generic_html"},
                },
            )
        )
        if len(leads) >= limit:
            break

    if not leads:
        raise CollectionError("empty_result", diagnostics=fetch_result.diagnostics.as_dict())
    return CollectionOutcome(leads=leads, diagnostics=fetch_result.diagnostics.as_dict())


def _collect_github_search_source(source: RadarSource, settings: Mapping[str, Any]) -> CollectionOutcome:
    limit = _resolve_collect_limit(source, settings, 20)
    queries = _source_queries(source)
    if not queries:
        raise CollectionError("parse_error")

    leads: list[Lead] = []
    seen_urls: set[str] = set()
    diagnostics: dict[str, Any] = {"queries_configured": len(queries), "queries_executed": 0}

    for query in queries:
        if len(leads) >= limit:
            break

        request_url = _build_request_url(
            source,
            {
                "q": query,
                "sort": "updated",
                "order": "desc",
                "per_page": min(100, max(10, limit)),
            },
        )
        fetch_result = _http_get(
            request_url,
            source,
            settings,
            headers={"Accept": "application/vnd.github+json"},
        )
        diagnostics.update(fetch_result.diagnostics.as_dict())
        diagnostics["queries_executed"] = int(diagnostics.get("queries_executed", 0) or 0) + 1
        try:
            payload = json.loads(fetch_result.text)
        except json.JSONDecodeError as exc:
            raise CollectionError("parse_error", diagnostics=fetch_result.diagnostics.as_dict()) from exc

        for lead in _parse_github_issue_items(source, payload, limit - len(leads), query=query):
            if lead.url in seen_urls:
                continue
            seen_urls.add(lead.url)
            leads.append(lead)
            if len(leads) >= limit:
                break

    if not leads:
        raise CollectionError("empty_result", diagnostics=diagnostics)
    leads, date_diagnostics = _filter_leads_for_lookback(leads, settings, source)
    return CollectionOutcome(leads=leads, diagnostics={**diagnostics, **date_diagnostics})


def _collect_structured_bounty_source(source: RadarSource, settings: Mapping[str, Any]) -> CollectionOutcome:
    limit = _resolve_collect_limit(source, settings, 20)
    parser_type = (source.parser_type or source.source_type or "").strip().lower()
    fetch_result = _http_get(source.url, source, settings)
    payload: Any

    body = fetch_result.text.strip()
    if body.startswith("{") or body.startswith("["):
        try:
            payload = json.loads(body)
        except json.JSONDecodeError as exc:
            raise CollectionError("parse_error", diagnostics=fetch_result.diagnostics.as_dict()) from exc
    else:
        if _looks_like_html(fetch_result.text, fetch_result.content_type) and not _SCRIPT_TAG_PATTERN.search(fetch_result.text):
            raise CollectionError("unexpected_html_response", diagnostics=fetch_result.diagnostics.as_dict())
        payload = _extract_json_blobs_from_html(fetch_result.text)

    leads = _parse_structured_bounty_items(source, payload, limit, parser_name=parser_type)
    if not leads:
        error_code = "parser_shape_mismatch" if payload else "empty_result"
        raise CollectionError(error_code, diagnostics=fetch_result.diagnostics.as_dict())
    leads, date_diagnostics = _filter_leads_for_lookback(leads, settings, source)
    return CollectionOutcome(
        leads=leads,
        diagnostics={
            **fetch_result.diagnostics.as_dict(),
            **date_diagnostics,
        },
    )


def _collect_api_source(source: RadarSource, settings: Mapping[str, Any]) -> CollectionOutcome:
    limit = _resolve_collect_limit(source, settings, 20)
    parser_type = (source.parser_type or source.source_type or "").strip().lower()
    request_params: dict[str, Any] = {}
    if parser_type == "hn_algolia":
        if source.query:
            request_params["query"] = source.query
        request_params["hitsPerPage"] = limit
    request_url = _build_request_url(source, request_params)
    fetch_result = _http_get(request_url, source, settings, headers={"Accept": "application/json"})
    body = fetch_result.text
    try:
        payload = json.loads(body)
    except json.JSONDecodeError as exc:
        error_code = "unexpected_html_response" if _looks_like_html(body, fetch_result.content_type) else "parse_error"
        raise CollectionError(error_code, diagnostics=fetch_result.diagnostics.as_dict()) from exc

    parser_diagnostics: dict[str, Any] = {}
    if parser_type == "hn_algolia":
        leads, parser_diagnostics = _parse_hn_algolia_items(source, payload, limit)
    elif parser_type == "himalayas_api":
        leads = _parse_himalayas_items(source, payload, limit)
    elif parser_type == "jobicy_api":
        leads = _parse_jobicy_items(source, payload, limit)
    elif parser_type == "remoteok_api":
        leads = _parse_remoteok_items(source, payload, limit)
    else:
        if isinstance(payload, list):
            entries = payload
        elif isinstance(payload, dict):
            entries = (
                payload.get("jobs")
                or payload.get("data")
                or payload.get("results")
                or payload.get("items")
                or []
            )
        else:
            entries = []

        if not isinstance(entries, list):
            raise CollectionError("parser_shape_mismatch", diagnostics=fetch_result.diagnostics.as_dict())

        leads = []
        for item in entries[:limit]:
            if not isinstance(item, dict):
                continue

            title = _normalize_spaces(
                str(item.get("title") or item.get("position") or item.get("jobTitle") or "")
            )
            text = _normalize_spaces(
                str(
                    item.get("description")
                    or item.get("summary")
                    or item.get("excerpt")
                    or item.get("content")
                    or title
                )
            )
            url = str(item.get("url") or item.get("link") or item.get("apply_url") or item.get("jobUrl") or source.url)
            published_at = _coerce_datetime(
                item.get("date")
                or item.get("published_at")
                or item.get("published")
                or item.get("created_at")
                or item.get("pubDate")
            )
            if not title and not text:
                continue

            leads.append(
                _lead_from_payload(
                    source,
                    {
                        "title": title or _derive_title(text, source.display_title),
                        "text": text or title,
                        "url": url,
                        "author": source.display_title,
                        "published_at": published_at.isoformat() if published_at else None,
                        "raw_payload": {"via": "api", "item": item},
                    },
                )
            )

    if not leads:
        error_code = "parser_shape_mismatch" if payload else "empty_result"
        raise CollectionError(error_code, diagnostics={**fetch_result.diagnostics.as_dict(), **parser_diagnostics})
    leads, date_diagnostics = _filter_leads_for_lookback(leads, settings, source)
    return CollectionOutcome(
        leads=leads,
        diagnostics={
            **fetch_result.diagnostics.as_dict(),
            **parser_diagnostics,
            **date_diagnostics,
        },
    )


def _collect_rss_source(source: RadarSource, settings: Mapping[str, Any]) -> CollectionOutcome:
    limit = _resolve_collect_limit(source, settings, 20)
    fetch_result = _http_get(
        source.url,
        source,
        settings,
        headers={"Accept": "application/rss+xml, application/xml, text/xml"},
    )
    if fetch_result.diagnostics.not_modified:
        return CollectionOutcome(
            leads=[],
            diagnostics={
                **fetch_result.diagnostics.as_dict(),
                "items_after_date_filter": 0,
                "skipped_old_count": 0,
                "missing_date_count": 0,
            },
        )
    body = fetch_result.text
    try:
        root = ET.fromstring(body)
    except ET.ParseError as exc:
        raise CollectionError("parse_error", diagnostics=fetch_result.diagnostics.as_dict()) from exc

    items = root.findall(".//item")
    if not items:
        items = root.findall(".//{http://www.w3.org/2005/Atom}entry")

    parser_type = (source.parser_type or source.source_type or "").strip().lower()
    if parser_type == "reddit_rss":
        leads = _parse_reddit_rss_items(source, items, limit)
    elif parser_type == "generic_job_rss":
        leads = _parse_generic_job_rss_items(source, items, limit)
    else:
        leads = _parse_generic_rss_items(source, items, limit)

    if not leads and _get_source_bool(source, "allow_empty_result", False):
        return CollectionOutcome(
            leads=[],
            diagnostics={
                **fetch_result.diagnostics.as_dict(),
                "items_after_date_filter": 0,
                "skipped_old_count": 0,
                "missing_date_count": 0,
            },
        )
    if not leads:
        raise CollectionError("empty_result", diagnostics=fetch_result.diagnostics.as_dict())
    leads, date_diagnostics = _filter_leads_for_lookback(leads, settings, source)
    return CollectionOutcome(
        leads=leads,
        diagnostics={
            **fetch_result.diagnostics.as_dict(),
            **date_diagnostics,
        },
    )


def _build_source_report_meta(
    source: RadarSource,
    settings: Mapping[str, Any],
    *,
    diagnostics: Mapping[str, Any] | None = None,
    proxy_ip: str = "",
) -> dict[str, Any]:
    proxy_config = _get_web_proxy_config(settings)
    meta = {
        "proxy_enabled": bool(proxy_config.get("enabled", False)),
        "proxy_source": str(proxy_config.get("source", "none") or "none"),
        "use_warmup": False,
        "allow_curl_cffi_fallback": _allow_curl_cffi_fallback(source, settings),
        "warmup_ok": False,
        "cookies_received": False,
        "transport_used": "",
        "fallback_used": False,
        "fallback_reason": "",
        "requests_status_code": None,
        "curl_cffi_status_code": None,
        "curl_cffi_error_type": "",
        "error_type": "",
        "recommendation": "keep",
        "soft_failure": False,
        "cooldown_until": "",
        "request_method": "GET",
        "request_url": source.url,
        "request_headers": {},
        "request_user_agent": _get_effective_user_agent(source, settings),
        "request_started_at": "",
        "request_elapsed_ms": None,
        "response_content_type": "",
        "skipped_due_to_cooldown": False,
        "if_none_match_sent": False,
        "if_modified_since_sent": False,
        "not_modified": False,
        "consecutive_rate_limited": 0,
        "timeout_seconds": _get_request_timeout(settings),
        "retry_attempts": _get_retry_attempts(settings, source),
        "request_delay_range": list(_get_request_delay_range(source, settings)),
        "reddit_source_delay_seconds": _get_reddit_source_delay_seconds(settings) if _is_reddit_source(source) else 0,
    }
    if diagnostics:
        meta.update(dict(diagnostics))
    if proxy_ip and bool(_get_web_settings(settings).get("debug_outbound_ip", False)):
        meta["outbound_ip_proxy"] = proxy_ip
    return meta


def collect_source(source: RadarSource, settings: Mapping[str, Any]) -> CollectionOutcome:
    parser_type = (source.parser_type or source.source_type or source.source_kind).strip().lower()
    source_kind = source.source_kind.strip().lower()

    if parser_type in _TELEGRAM_TYPES or source_kind.startswith("telegram"):
        return _collect_telegram_source(source, settings)
    if parser_type == "github_issue":
        return _collect_github_search_source(source, settings)
    if parser_type == "freelancer_api":
        return _collect_freelancer_api_source(source, settings)
    if parser_type in {"algora_bounty", "opire_bounty"}:
        return _collect_structured_bounty_source(source, settings)
    if parser_type in _GENERIC_HTML_TYPES:
        return _collect_generic_html_source(source, settings)
    if parser_type in _API_TYPES:
        return _collect_api_source(source, settings)
    if parser_type in _RSS_TYPES:
        return _collect_rss_source(source, settings)
    raise CollectionError("unsupported_parser")


def collect_sources(
    sources: Iterable[RadarSource],
    settings: Mapping[str, Any],
) -> dict[str, Any]:
    leads: list[Lead] = []
    reports: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    proxy_ip = ""
    if bool(_get_web_settings(settings).get("debug_outbound_ip", False)):
        proxy_diag = get_proxy_diagnostics(settings)
        proxy_ip = str(proxy_diag.get("outbound_ip_proxy", "") or "")

    for source in sources:
        started_at = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
        try:
            outcome = collect_source(source, settings)
            leads.extend(outcome.leads)
            reports.append(
                {
                    "source_id": source.id,
                    "parser_type": source.parser_type or source.source_type,
                    "status": "ok",
                    "items_found": len(outcome.leads),
                    "error_code": "",
                    "error_type": "",
                    "started_at": started_at,
                    "finished_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
                    **_build_source_report_meta(source, settings, diagnostics=outcome.diagnostics, proxy_ip=proxy_ip),
                }
            )
        except CollectionError as exc:
            diagnostics = dict(exc.diagnostics)
            diagnostics.setdefault("error_type", _extract_error_type(exc.code))
            if exc.code == "unsupported_parser":
                diagnostics.setdefault("recommendation", "disabled")
            report_status = "warning" if diagnostics.get("soft_failure") else "error"
            error_payload = {
                "source_id": source.id,
                "parser_type": source.parser_type or source.source_type,
                "status": report_status,
                "items_found": 0,
                "error_code": exc.code,
                "error_type": _extract_error_type(exc.code),
                "started_at": started_at,
                "finished_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
                **_build_source_report_meta(source, settings, diagnostics=diagnostics, proxy_ip=proxy_ip),
            }
            reports.append(error_payload)
            if diagnostics.get("soft_failure"):
                warnings.append(error_payload)
            else:
                errors.append(error_payload)
        except Exception as exc:
            error_payload = {
                "source_id": source.id,
                "parser_type": source.parser_type or source.source_type,
                "status": "error",
                "items_found": 0,
                "error_code": f"unexpected:{exc.__class__.__name__}",
                "error_type": "unexpected",
                "started_at": started_at,
                "finished_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
                **_build_source_report_meta(
                    source,
                    settings,
                    diagnostics={"error_type": "unexpected", "recommendation": "manual_later"},
                    proxy_ip=proxy_ip,
                ),
            }
            reports.append(error_payload)
            errors.append(error_payload)

    return {
        "leads": leads,
        "reports": reports,
        "errors": errors,
        "warnings": warnings,
    }
