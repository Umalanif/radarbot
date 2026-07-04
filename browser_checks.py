from __future__ import annotations

import html
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any, Mapping
from urllib.parse import urljoin, urlsplit

from models import Lead, RadarSource

try:
    from camoufox.sync_api import Camoufox
except ImportError:
    Camoufox = None


_GENERIC_HTML_TYPES = {"generic_cards", "generic_html", "peopleperhour"}
_LOGIN_HINTS = (
    "sign in",
    "log in",
    "login",
    "create account",
    "register to view",
    "login to view",
    "join to view",
    "please sign in",
    "voydite",
    "avtorizuytes",
    "zaregistriruytes",
    "войдите",
    "авторизуйтесь",
    "зарегистрируйтесь",
)
_BLOCK_HINTS = (
    "access denied",
    "forbidden",
    "blocked",
    "unusual traffic",
    "verify you are human",
    "enable javascript and cookies",
    "cloudflare",
    "checking your browser",
)
_CAPTCHA_HINTS = (
    "captcha",
    "recaptcha",
    "hcaptcha",
    "turnstile",
    "verify you are human",
    "unusual traffic",
    "checking your browser",
    "cloudflare",
)
_CHALLENGE_HINTS = (
    "cloudflare",
    "checking your browser",
    "verify you are human",
    "cf-challenge",
    "challenge-platform",
    "access denied",
    "unusual traffic",
)
_LOGIN_URL_HINTS = ("login", "log-in", "signin", "sign-in", "signup", "sign-up", "auth")
_PROXY_NONE_ALIASES = {"", "none", "direct", "no-proxy", "no_proxy"}
_IP_PATTERN = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")
_ROOT_SHELL_HINTS = (
    'id="root"',
    "id='root'",
    'id="app"',
    "id='app'",
    "__next",
    "__nuxt",
    "data-reactroot",
)
_ORDER_TEXT_HINTS = (
    "budget",
    "hourly",
    "fixed price",
    "fixed-price",
    "posted",
    "proposals",
    "bids",
    "apply",
    "description",
    "project",
    "job",
)
_ORDER_URL_HINTS = (
    "/job",
    "/jobs/",
    "/project",
    "/projects/",
    "/freelance-jobs/",
)
_HOMEPAGE_CLEAN_HINTS = (
    "find talent",
    "find work",
    "hire freelancers",
    "categories",
    "enterprise",
)


def _normalize_spaces(value: str) -> str:
    return re.sub(r"\s+", " ", value or "").strip()


def _strip_html(value: str) -> str:
    text = re.sub(r"(?i)<br\s*/?>", "\n", value or "")
    text = re.sub(r"(?s)<[^>]+>", " ", text)
    return _normalize_spaces(html.unescape(text))


def _contains_any(haystack: str, needles: tuple[str, ...]) -> bool:
    lowered = str(haystack or "").lower()
    return any(needle in lowered for needle in needles)


def _mask_text(value: str) -> str:
    text = str(value or "")
    if not text:
        return ""
    if len(text) <= 4:
        return "*" * len(text)
    return f"{text[:2]}***{text[-2:]}"


def _normalize_proxy_mode(value: str) -> str:
    normalized = str(value or "").strip().lower()
    if normalized in _PROXY_NONE_ALIASES:
        return "none"
    if normalized in {"http", "bridge", "socks5", "socks5_auth"}:
        return normalized
    if normalized in {"env", "current", "current_proxy", "socks5-auth", "socks5auth"}:
        return "socks5_auth"
    return "none"


def _build_base_result(url: str, *, proxy_mode: str) -> dict[str, Any]:
    return {
        "camoufox_available": Camoufox is not None,
        "camoufox_binary_ok": False,
        "camoufox_binary_path": "",
        "browser_proxy_supported": Camoufox is not None,
        "proxy_mode": proxy_mode,
        "proxy_enabled": False,
        "proxy_source": "none",
        "proxy_type": "",
        "proxy_auth_used": False,
        "proxy_server_masked": "",
        "current_proxy_mode": "",
        "current_proxy_usable": False,
        "failure_reason": "",
        "browser_started": False,
        "test_url": url,
        "final_url": "",
        "title": "",
        "status_code": None,
        "html_length": 0,
        "visible_text_length": 0,
        "outbound_ip": "",
        "blocked_detected": False,
        "login_required_detected": False,
        "captcha_detected": False,
        "cloudflare_or_challenge_detected": False,
        "cards_count": 0,
        "error_type": "",
        "error_message_sanitized": "",
        "recommendation": "camoufox_not_viable",
    }


def _camoufox_binary_state() -> tuple[bool, str]:
    try:
        completed = subprocess.run(
            [sys.executable, "-m", "camoufox", "path"],
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
    except Exception:
        return False, ""

    candidate = (completed.stdout or "").strip()
    if completed.returncode != 0 or not candidate:
        return False, ""
    return Path(candidate).exists(), candidate


def _collect_secret_values(settings: Mapping[str, Any]) -> list[str]:
    values: list[str] = []
    for section_name in ("web",):
        section = settings.get(section_name, {})
        if not isinstance(section, Mapping):
            continue
        for proxy_name in ("proxy", "browser_proxy"):
            proxy_config = section.get(proxy_name, {})
            if not isinstance(proxy_config, Mapping):
                continue
            for key in ("proxy_url", "username", "password"):
                value = str(proxy_config.get(key, "") or "").strip()
                if value:
                    values.append(value)
    for key in (
        "HTTP_PROXY_PASSWORD",
        "BROWSER_PROXY_PASSWORD",
        "BROWSER_SOCKS5_PROXY_PASSWORD",
        "SOCKS5_PROXY_PASSWORD",
        "PROXY_PASSWORD",
    ):
        value = os.getenv(key, "").strip()
        if value:
            values.append(value)
    return sorted(set(values), key=len, reverse=True)


def _sanitize_error_message(message: str, settings: Mapping[str, Any]) -> str:
    sanitized = str(message or "").strip()
    for secret in _collect_secret_values(settings):
        sanitized = sanitized.replace(secret, _mask_text(secret))
    return sanitized


def _build_payload(*, server: str, username: str = "", password: str = "", bypass: str = "") -> dict[str, str]:
    payload = {"server": server}
    if username:
        payload["username"] = username
    if password:
        payload["password"] = password
    if bypass:
        payload["bypass"] = bypass
    return payload


def _normalize_launch_options(options: Mapping[str, Any] | None = None) -> dict[str, Any]:
    payload = dict(options or {})
    proxy_override = str(payload.get("proxy_server_override", "") or "").strip()
    if proxy_override:
        payload["proxy_override"] = {
            "server": proxy_override,
        }
    else:
        payload["proxy_override"] = None
    payload["persistent_profile"] = str(payload.get("persistent_profile", "") or "").strip()
    payload["locale"] = str(payload.get("locale", "") or "").strip()
    payload["timezone"] = str(payload.get("timezone", "") or "").strip()
    payload["headful"] = bool(payload.get("headful", False))
    payload["geoip"] = bool(payload.get("geoip", False))
    payload["entry_homepage_first"] = bool(payload.get("entry_homepage_first", False))
    payload["debug_dir"] = str(payload.get("debug_dir", "") or "").strip()
    return payload


def _build_http_proxy_candidate() -> dict[str, Any]:
    bypass = os.getenv("BROWSER_PROXY_BYPASS", "").strip()
    host = os.getenv("HTTP_PROXY_HOST", "").strip()
    port = os.getenv("HTTP_PROXY_PORT", "").strip()
    username = os.getenv("HTTP_PROXY_USERNAME", "").strip()
    password = os.getenv("HTTP_PROXY_PASSWORD", "").strip()

    if host and port:
        server = f"http://{host}:{port}"
        return {
            "enabled": True,
            "source": "HTTP_PROXY_HOST",
            "proxy_type": "http",
            "proxy_auth_used": bool(username or password),
            "proxy_server_masked": server,
            "proxy_payload": _build_payload(server=server, username=username, password=password, bypass=bypass),
            "error_type": "",
        }

    proxy_url = os.getenv("BROWSER_HTTP_PROXY", "").strip() or os.getenv("HTTP_PROXY_BROWSER", "").strip()
    if proxy_url:
        match = re.match(r"^(?P<scheme>https?)://(?:(?P<user>[^:@/]+)(?::(?P<password>[^@/]*))?@)?(?P<host>[^:/]+):(?P<port>\d+)$", proxy_url, re.I)
        if match:
            scheme = match.group("scheme").lower()
            user = username or (match.group("user") or "")
            pwd = password or (match.group("password") or "")
            server = f"{scheme}://{match.group('host')}:{match.group('port')}"
            return {
                "enabled": True,
                "source": "BROWSER_HTTP_PROXY" if os.getenv("BROWSER_HTTP_PROXY", "").strip() else "HTTP_PROXY_BROWSER",
                "proxy_type": scheme,
                "proxy_auth_used": bool(user or pwd),
                "proxy_server_masked": server,
                "proxy_payload": _build_payload(server=server, username=user, password=pwd, bypass=bypass),
                "error_type": "",
            }

    return {
        "enabled": False,
        "source": "none",
        "proxy_type": "",
        "proxy_auth_used": False,
        "proxy_server_masked": "",
        "proxy_payload": None,
        "error_type": "browser_http_proxy_not_configured",
    }


def _build_socks5_proxy_candidate() -> dict[str, Any]:
    host = os.getenv("BROWSER_SOCKS5_PROXY_HOST", "").strip() or os.getenv("SOCKS5_PROXY_HOST", "").strip()
    port = os.getenv("BROWSER_SOCKS5_PROXY_PORT", "").strip() or os.getenv("SOCKS5_PROXY_PORT", "").strip()
    username = os.getenv("BROWSER_SOCKS5_PROXY_USERNAME", "").strip() or os.getenv("SOCKS5_PROXY_USERNAME", "").strip()
    password = os.getenv("BROWSER_SOCKS5_PROXY_PASSWORD", "").strip() or os.getenv("SOCKS5_PROXY_PASSWORD", "").strip()
    bypass = os.getenv("BROWSER_PROXY_BYPASS", "").strip()

    if not host or not port:
        return {
            "enabled": False,
            "source": "none",
            "proxy_type": "",
            "proxy_auth_used": False,
            "proxy_server_masked": "",
            "proxy_payload": None,
            "error_type": "browser_socks5_proxy_not_configured",
        }

    server = f"socks5://{host}:{port}"
    return {
        "enabled": True,
        "source": "SOCKS5_PROXY_HOST" if os.getenv("SOCKS5_PROXY_HOST", "").strip() else "BROWSER_SOCKS5_PROXY_HOST",
        "proxy_type": "socks5",
        "proxy_auth_used": bool(username or password),
        "proxy_server_masked": server,
        "proxy_payload": _build_payload(server=server, username=username, password=password, bypass=bypass),
        "error_type": "",
    }


def _build_current_socks5_auth_candidate(settings: Mapping[str, Any]) -> dict[str, Any]:
    web_settings = settings.get("web", {})
    web_proxy = web_settings.get("proxy", {}) if isinstance(web_settings, Mapping) else {}
    if not isinstance(web_proxy, Mapping):
        web_proxy = {}
    host = str(web_proxy.get("host", "") or "")
    port = web_proxy.get("port")
    username = str(web_proxy.get("username", "") or "")
    password = str(web_proxy.get("password", "") or "")
    bypass = os.getenv("BROWSER_PROXY_BYPASS", "").strip()

    if not host or not port:
        return {
            "enabled": False,
            "source": str(web_proxy.get("source", "none") or "none"),
            "proxy_type": str(web_proxy.get("type", "") or ""),
            "proxy_auth_used": bool(username or password),
            "proxy_server_masked": "",
            "proxy_payload": None,
            "error_type": "browser_env_proxy_not_configured",
        }

    server = f"socks5://{host}:{port}"
    return {
        "enabled": bool(web_proxy.get("enabled", False)),
        "source": str(web_proxy.get("source", "none") or "none"),
        "proxy_type": "socks5",
        "proxy_auth_used": bool(username or password),
        "proxy_server_masked": server,
        "proxy_payload": _build_payload(server=server, username=username, password=password, bypass=bypass),
        "error_type": "",
    }


def _build_bridge_proxy_candidate() -> dict[str, Any]:
    proxy_server = os.getenv("BROWSER_PROXY_SERVER", "").strip()
    username = os.getenv("BROWSER_PROXY_USERNAME", "").strip()
    password = os.getenv("BROWSER_PROXY_PASSWORD", "").strip()
    bypass = os.getenv("BROWSER_PROXY_BYPASS", "").strip()

    if not proxy_server:
        return {
            "enabled": False,
            "source": "none",
            "proxy_type": "",
            "proxy_auth_used": False,
            "proxy_server_masked": "",
            "proxy_payload": None,
            "error_type": "browser_proxy_server_not_configured",
        }

    match = re.match(r"^(?P<scheme>https?)://(?:(?P<user>[^:@/]+)(?::(?P<password>[^@/]*))?@)?(?P<host>[^:/]+):(?P<port>\d+)$", proxy_server, re.I)
    if not match:
        return {
            "enabled": False,
            "source": "BROWSER_PROXY_SERVER",
            "proxy_type": "",
            "proxy_auth_used": bool(username or password),
            "proxy_server_masked": proxy_server,
            "proxy_payload": None,
            "error_type": "browser_proxy_invalid",
        }

    scheme = match.group("scheme").lower()
    user = username or (match.group("user") or "")
    pwd = password or (match.group("password") or "")
    server = f"{scheme}://{match.group('host')}:{match.group('port')}"
    return {
        "enabled": True,
        "source": "BROWSER_PROXY_SERVER",
        "proxy_type": scheme,
        "proxy_auth_used": bool(user or pwd),
        "proxy_server_masked": server,
        "proxy_payload": _build_payload(server=server, username=user, password=pwd, bypass=bypass),
        "error_type": "",
    }


def _resolve_proxy_settings(settings: Mapping[str, Any], proxy_mode: str) -> dict[str, Any]:
    normalized_mode = _normalize_proxy_mode(proxy_mode)

    if normalized_mode == "none":
        return {
            "proxy_mode": "none",
            "proxy_enabled": False,
            "proxy_source": "none",
            "proxy_type": "",
            "proxy_auth_used": False,
            "proxy_server_masked": "",
            "proxy_payload": None,
            "error_type": "",
        }

    if normalized_mode == "http":
        selected = _build_http_proxy_candidate()
    elif normalized_mode == "bridge":
        selected = _build_bridge_proxy_candidate()
    elif normalized_mode == "socks5":
        selected = _build_socks5_proxy_candidate()
    else:
        normalized_mode = "socks5_auth"
        selected = _build_current_socks5_auth_candidate(settings)

    return {
        "proxy_mode": normalized_mode,
        "proxy_enabled": bool(selected.get("enabled", False)),
        "proxy_source": str(selected.get("source", "none") or "none"),
        "proxy_type": str(selected.get("proxy_type", "") or ""),
        "proxy_auth_used": bool(selected.get("proxy_auth_used", False)),
        "proxy_server_masked": str(selected.get("proxy_server_masked", "") or ""),
        "proxy_payload": selected.get("proxy_payload"),
        "error_type": str(selected.get("error_type", "") or ""),
    }


def _resolve_proxy_settings_with_override(
    settings: Mapping[str, Any],
    proxy_mode: str,
    *,
    proxy_server_override: str = "",
) -> dict[str, Any]:
    proxy_override = str(proxy_server_override or "").strip()
    if proxy_override:
        return {
            "proxy_mode": "bridge",
            "proxy_enabled": True,
            "proxy_source": "cli_bridge_proxy",
            "proxy_type": "http",
            "proxy_auth_used": False,
            "proxy_server_masked": proxy_override,
            "proxy_payload": {"server": proxy_override},
            "error_type": "",
        }
    return _resolve_proxy_settings(settings, proxy_mode)


def _classify_browser_error(exc: Exception) -> str:
    message = str(exc or "").lower()
    if "socks5 proxy authentication" in message:
        return "proxy_auth_unsupported"
    if "proxy authentication" in message:
        return "proxy_auth_failed"
    if "geoip extra" in message:
        return "camoufox_geoip_missing"
    if "browser has been closed" in message:
        return "browser_closed"
    return exc.__class__.__name__


def _extract_outbound_ip(visible_text: str, html_text: str) -> str:
    combined = "\n".join(part for part in (visible_text, html_text) if part)
    matches = _IP_PATTERN.findall(combined)
    return matches[0] if matches else ""


def _recommendation_for_proxy_error(proxy_mode: str, error_type: str) -> str:
    if error_type == "proxy_auth_unsupported":
        return "proxy_auth_unsupported"
    if proxy_mode == "http":
        return "browser_http_proxy_required"
    if proxy_mode == "bridge":
        return "local_bridge_required"
    return "camoufox_not_viable"


def _failure_reason_for(proxy_mode: str, error_type: str) -> str:
    if proxy_mode == "socks5_auth" and error_type in {"proxy_auth_unsupported", "proxy_auth_failed"}:
        return "socks5_auth_unsupported_or_failed"
    if error_type == "browser_http_proxy_not_configured":
        return "http_proxy_not_configured"
    if error_type == "browser_socks5_proxy_not_configured":
        return "socks5_proxy_not_configured"
    if error_type == "browser_proxy_server_not_configured":
        return "bridge_not_configured"
    return error_type


def _launch_browser_and_capture(
    url: str,
    settings: Mapping[str, Any],
    *,
    proxy_mode: str,
    timeout_ms: int = 40_000,
    delay_after_load_ms: int = 3_500,
    launch_options: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    result = _build_base_result(url, proxy_mode=proxy_mode)
    binary_ok, binary_path = _camoufox_binary_state()
    result["camoufox_binary_ok"] = binary_ok
    result["camoufox_binary_path"] = binary_path

    normalized_launch_options = _normalize_launch_options(launch_options)
    proxy_settings = _resolve_proxy_settings_with_override(
        settings,
        proxy_mode,
        proxy_server_override=str(normalized_launch_options.get("proxy_server_override", "") or ""),
    )
    result.update(
        {
            "proxy_mode": proxy_settings["proxy_mode"],
            "proxy_enabled": proxy_settings["proxy_enabled"],
            "proxy_source": proxy_settings["proxy_source"],
            "proxy_type": proxy_settings["proxy_type"],
            "proxy_auth_used": proxy_settings["proxy_auth_used"],
            "proxy_server_masked": proxy_settings["proxy_server_masked"],
            "current_proxy_mode": proxy_settings["proxy_mode"],
        }
    )

    if not result["camoufox_available"]:
        result["error_type"] = "camoufox_unavailable"
        result["failure_reason"] = "camoufox_unavailable"
        result["recommendation"] = "camoufox_not_viable"
        return result
    if not result["camoufox_binary_ok"]:
        result["error_type"] = "camoufox_binary_missing"
        result["failure_reason"] = "camoufox_binary_missing"
        result["recommendation"] = "camoufox_not_viable"
        return result
    if proxy_settings["error_type"]:
        result["error_type"] = proxy_settings["error_type"]
        result["failure_reason"] = _failure_reason_for(proxy_settings["proxy_mode"], result["error_type"])
        result["recommendation"] = _recommendation_for_proxy_error(proxy_settings["proxy_mode"], result["error_type"])
        return result

    html_text = ""
    visible_text = ""
    page_meta: dict[str, Any] = {}
    try:
        with Camoufox(
            headless=not normalized_launch_options["headful"],
            os="windows",
            proxy=proxy_settings["proxy_payload"],
            geoip=(
                True
                if normalized_launch_options["geoip"]
                else bool(proxy_settings["proxy_payload"])
            ),
            locale=normalized_launch_options["locale"] or None,
            persistent_context=bool(normalized_launch_options["persistent_profile"]),
            user_data_dir=normalized_launch_options["persistent_profile"] or None,
            timezone_id=normalized_launch_options["timezone"] or None,
        ) as browser:
            result["browser_started"] = True
            page = browser.new_page()
            page.set_default_timeout(timeout_ms)
            page.set_default_navigation_timeout(timeout_ms)
            response = page.goto(url, wait_until="domcontentloaded", timeout=timeout_ms)
            if response is not None:
                result["status_code"] = int(response.status)
            try:
                page.wait_for_load_state("networkidle", timeout=5_000)
            except Exception:
                page.wait_for_timeout(delay_after_load_ms)

            result["final_url"] = page.url
            result["title"] = page.title()
            html_text = page.content() or ""
            try:
                visible_text = page.locator("body").inner_text(timeout=5_000) or ""
            except Exception:
                visible_text = ""
            try:
                page_meta = page.evaluate(
                    """() => ({
                        locale: Intl.DateTimeFormat().resolvedOptions().locale || "",
                        timezone: Intl.DateTimeFormat().resolvedOptions().timeZone || "",
                        navigatorLanguage: navigator.language || "",
                        navigatorLanguages: Array.isArray(navigator.languages) ? navigator.languages : [],
                    })"""
                ) or {}
            except Exception:
                page_meta = {}
            if normalized_launch_options["debug_dir"]:
                debug_dir = Path(normalized_launch_options["debug_dir"])
                debug_dir.mkdir(parents=True, exist_ok=True)
                suffix = re.sub(r"[^a-z0-9]+", "_", urlsplit(url).netloc.lower()).strip("_") or "page"
                page.screenshot(path=str(debug_dir / f"{suffix}.png"))
    except Exception as exc:
        result["error_type"] = _classify_browser_error(exc)
        result["error_message_sanitized"] = _sanitize_error_message(str(exc or ""), settings)
        result["failure_reason"] = _failure_reason_for(proxy_settings["proxy_mode"], result["error_type"])
        result["recommendation"] = _recommendation_for_proxy_error(proxy_settings["proxy_mode"], result["error_type"])
        return result

    result["html_length"] = len(html_text)
    result["visible_text_length"] = len(_normalize_spaces(visible_text))
    result["outbound_ip"] = _extract_outbound_ip(visible_text, html_text)
    result["current_proxy_usable"] = bool(proxy_settings["proxy_enabled"] and result["browser_started"])
    result["recommendation"] = "browser_transport_ok"
    return {
        **result,
        "_html_text": html_text,
        "_visible_text": visible_text,
        "_page_meta": page_meta,
    }


def run_browser_proxy_check(
    settings: Mapping[str, Any],
    *,
    test_url: str,
    proxy_mode: str,
) -> dict[str, Any]:
    navigation = _launch_browser_and_capture(test_url, settings, proxy_mode=proxy_mode)
    navigation.pop("_html_text", None)
    navigation.pop("_visible_text", None)
    return navigation


def _is_generic_html_source(source: RadarSource) -> bool:
    parser_type = (source.parser_type or source.source_type or source.source_kind).strip().lower()
    return parser_type in _GENERIC_HTML_TYPES


def _extract_generic_html_leads(source: RadarSource, html_text: str, limit: int = 15) -> list[Lead]:
    anchor_pattern = re.compile(r'<a[^>]+href="(?P<href>[^"]+)"[^>]*>(?P<label>.*?)</a>', re.S | re.I)
    seen_urls: set[str] = set()
    leads: list[Lead] = []

    for match in anchor_pattern.finditer(html_text):
        label = _strip_html(match.group("label"))
        href = html.unescape(match.group("href"))
        if len(label) < 18 or href.startswith("#") or href.lower().startswith("javascript:"):
            continue

        absolute_url = urljoin(source.url, href)
        if absolute_url in seen_urls:
            continue

        seen_urls.add(absolute_url)
        leads.append(
            Lead.from_payload(
                {
                    "source_id": source.id,
                    "source_type": source.parser_type or source.source_type,
                    "source_priority": source.priority,
                    "source_title": source.display_title,
                    "title": label[:140],
                    "text": label,
                    "url": absolute_url,
                    "author": source.display_title,
                    "raw_payload": {"via": "browser_check_generic_html"},
                },
                source=source,
            )
        )
        if len(leads) >= limit:
            break

    return leads


def run_browser_check(
    source: RadarSource,
    settings: Mapping[str, Any],
    *,
    proxy_mode: str,
) -> dict[str, Any]:
    navigation = _launch_browser_and_capture(source.url, settings, proxy_mode=proxy_mode)
    html_text = str(navigation.pop("_html_text", "") or "")
    visible_text = str(navigation.pop("_visible_text", "") or "")
    result = {
        **navigation,
        "source_id": source.id,
        "url": source.url,
        "blocked_detected": False,
        "login_required_detected": False,
        "captcha_detected": False,
        "cloudflare_or_challenge_detected": False,
        "cards_count": 0,
    }

    if not result["browser_started"]:
        result["current_proxy_usable"] = bool(result["proxy_enabled"] and result["browser_started"])
        result["recommendation"] = result["recommendation"] or "keep_requests_only"
        return result

    combined_text = "\n".join(part for part in (result["final_url"], result["title"], html_text, visible_text) if part)
    normalized_text = combined_text.lower()
    result["blocked_detected"] = _contains_any(normalized_text, _BLOCK_HINTS)
    result["captcha_detected"] = _contains_any(normalized_text, _CAPTCHA_HINTS)
    result["cloudflare_or_challenge_detected"] = _contains_any(normalized_text, _CHALLENGE_HINTS)
    result["login_required_detected"] = _contains_any(normalized_text, _LOGIN_HINTS) or _contains_any(
        result["final_url"],
        _LOGIN_URL_HINTS,
    )

    leads: list[Lead] = []
    if _is_generic_html_source(source):
        leads = _extract_generic_html_leads(source, html_text)
    result["cards_count"] = len(leads)

    if result["captcha_detected"]:
        result["error_type"] = result["error_type"] or "captcha_detected"
        result["recommendation"] = "captcha_blocked"
    elif result["cloudflare_or_challenge_detected"] or result["blocked_detected"] or result["status_code"] == 403:
        result["error_type"] = result["error_type"] or "anti_bot_or_login_required"
        result["recommendation"] = "anti_bot_still_blocked"
    elif result["login_required_detected"]:
        result["error_type"] = result["error_type"] or "login_required"
        result["recommendation"] = "login_required_manual_later"
    elif result["cards_count"] > 0:
        result["recommendation"] = "browser_fallback_candidate"
    elif result["html_length"] > 0 or result["visible_text_length"] > 0:
        result["recommendation"] = "parser_needs_update"
    else:
        result["recommendation"] = "keep_requests_only"

    return result


def _has_visible_order_signals(source: RadarSource, html_text: str, visible_text: str, cards_count: int) -> bool:
    if cards_count > 0:
        return True

    combined_visible = _normalize_spaces(visible_text).lower()
    combined_html = html_text.lower()
    hint_hits = sum(1 for hint in _ORDER_TEXT_HINTS if hint in combined_visible)
    url_hits = sum(1 for hint in _ORDER_URL_HINTS if hint in combined_html)

    if source.id.startswith("upwork_"):
        return bool(url_hits >= 2 and hint_hits >= 2)
    if source.id.startswith("freelancehunt") or source.id.startswith("workana_") or source.id.startswith("guru_"):
        return bool(url_hits >= 1 and hint_hits >= 2)
    return bool(hint_hits >= 3 and url_hits >= 1)


def _looks_like_empty_js_shell(
    html_text: str,
    visible_text: str,
    *,
    visible_order_cards: bool,
    login_required: bool,
    captcha_or_challenge: bool,
) -> bool:
    if visible_order_cards or login_required or captcha_or_challenge:
        return False

    normalized_visible = _normalize_spaces(visible_text)
    html_length = len(html_text)
    text_length = len(normalized_visible)
    has_root_shell = any(hint in html_text for hint in _ROOT_SHELL_HINTS)

    if html_length >= 4_000 and text_length <= 250:
        return True
    if html_length >= 2_500 and text_length <= 120 and has_root_shell:
        return True
    return False


def _build_open_check_recommendation(
    *,
    transport_ok: bool,
    visible_order_cards: bool | None,
    login_required: bool,
    captcha_or_challenge: bool,
    empty_js_shell: bool,
) -> tuple[str, str]:
    if not transport_ok:
        return "disable_no_public_content", "transport_failed"
    if captcha_or_challenge:
        return "keep_manual_later_captcha_or_antibot", "captcha_or_antibot_detected"
    if login_required:
        return "keep_manual_later_login_required", "login_required"
    if visible_order_cards is True:
        return "enable_browser_candidate", "public_order_cards_visible"
    if empty_js_shell:
        return "disable_no_public_content", "empty_js_shell_without_public_orders"
    return "parser_needed", "page_loaded_but_public_order_cards_not_confirmed"


def _root_homepage_url(url: str) -> str:
    parsed = urlsplit(url)
    return f"{parsed.scheme}://{parsed.netloc}/"


def _classify_homepage_result(
    *,
    final_url: str,
    page_title: str,
    html_text: str,
    visible_text: str,
) -> str:
    combined_text = "\n".join(part for part in (final_url, page_title, html_text, visible_text) if part).lower()
    if _contains_any(combined_text, _CAPTCHA_HINTS):
        return "homepage_captcha"
    if _contains_any(combined_text, _CHALLENGE_HINTS) or _contains_any(combined_text, _BLOCK_HINTS):
        return "homepage_challenge"
    if _contains_any(combined_text, _LOGIN_HINTS) and not _contains_any(combined_text, _HOMEPAGE_CLEAN_HINTS):
        return "homepage_login_wall"
    return "homepage_clean"


def _classify_target_result(payload: Mapping[str, Any]) -> str:
    if bool(payload.get("captcha_or_challenge")):
        return "target_captcha_or_challenge"
    if bool(payload.get("login_required")):
        return "target_login_required"
    if bool(payload.get("visible_order_cards")) and bool(payload.get("useful_public_content")):
        return "target_public_order_cards"
    if bool(payload.get("empty_js_shell")):
        return "target_empty_js_shell"
    return "target_no_public_confirmation"


def _infer_country_from_locale(locale_value: str) -> str:
    text = str(locale_value or "").strip()
    if "-" in text:
        return text.rsplit("-", 1)[-1].upper()
    if "_" in text:
        return text.rsplit("_", 1)[-1].upper()
    return ""


def run_browser_open_check(
    source: RadarSource,
    settings: Mapping[str, Any],
    *,
    proxy_mode: str,
    launch_options: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    normalized_launch_options = _normalize_launch_options(launch_options)
    if normalized_launch_options["entry_homepage_first"]:
        homepage_url = _root_homepage_url(source.url)
        homepage_navigation = _launch_browser_and_capture(
            homepage_url,
            settings,
            proxy_mode=proxy_mode,
            timeout_ms=15_000,
            delay_after_load_ms=1_500,
            launch_options=normalized_launch_options,
        )
        homepage_html = str(homepage_navigation.pop("_html_text", "") or "")
        homepage_text = str(homepage_navigation.pop("_visible_text", "") or "")
        homepage_meta = dict(homepage_navigation.pop("_page_meta", {}) or {})
        homepage_result = _classify_homepage_result(
            final_url=str(homepage_navigation.get("final_url", "") or ""),
            page_title=str(homepage_navigation.get("title", "") or ""),
            html_text=homepage_html,
            visible_text=homepage_text,
        )
        result: dict[str, Any] = {
            "source_id": source.id,
            "url": source.url,
            "proxy_exit_ip": str(homepage_navigation.get("outbound_ip", "") or ""),
            "detected_country": _infer_country_from_locale(
                str(homepage_meta.get("locale") or homepage_meta.get("navigatorLanguage") or "")
            ),
            "detected_timezone": str(homepage_meta.get("timezone", "") or ""),
            "detected_locale": str(homepage_meta.get("locale") or homepage_meta.get("navigatorLanguage") or ""),
            "homepage_result": homepage_result,
            "target_result": "not_opened",
            "final_recommendation": "keep_manual_later_login_required",
            "transport_ok": bool(homepage_navigation.get("browser_started")),
            "final_url": str(homepage_navigation.get("final_url", "") or ""),
            "page_title": str(homepage_navigation.get("title", "") or ""),
            "html_length": int(homepage_navigation.get("html_length", 0) or 0),
            "text_length": len(_normalize_spaces(homepage_text)),
            "visible_order_cards": None,
            "login_required": False,
            "captcha_or_challenge": homepage_result in {"homepage_challenge", "homepage_captcha"},
            "empty_js_shell": False,
            "useful_public_content": False,
            "recommendation": "keep_manual_later_captcha_or_antibot",
            "short_reason": homepage_result,
        }
        if normalized_launch_options["debug_dir"]:
            debug_dir = Path(normalized_launch_options["debug_dir"])
            debug_dir.mkdir(parents=True, exist_ok=True)
            (debug_dir / "upwork_homepage.png").write_bytes((debug_dir / "www_upwork_com.png").read_bytes()) if (debug_dir / "www_upwork_com.png").exists() else None
        if not result["transport_ok"]:
            result["homepage_result"] = "homepage_transport_failed"
            result["final_recommendation"] = "keep_manual_later_captcha_or_antibot"
            result["recommendation"] = "disable_no_public_content"
            result["short_reason"] = str(homepage_navigation.get("failure_reason") or homepage_navigation.get("error_type") or "transport_failed")
            return result
        if homepage_result == "homepage_captcha":
            result["final_recommendation"] = "keep_manual_later_captcha_or_antibot"
            return result
        if homepage_result == "homepage_challenge":
            result["final_recommendation"] = "keep_manual_later_captcha_or_antibot"
            return result
        if homepage_result == "homepage_login_wall":
            result["final_recommendation"] = "keep_manual_later_login_required"
            result["recommendation"] = "keep_manual_later_login_required"
            return result

        target_navigation = _launch_browser_and_capture(
            source.url,
            settings,
            proxy_mode=proxy_mode,
            timeout_ms=15_000,
            delay_after_load_ms=1_500,
            launch_options=normalized_launch_options,
        )
        html_text = str(target_navigation.pop("_html_text", "") or "")
        visible_text = str(target_navigation.pop("_visible_text", "") or "")
        page_meta = dict(target_navigation.pop("_page_meta", {}) or {})
        if normalized_launch_options["debug_dir"]:
            debug_dir = Path(normalized_launch_options["debug_dir"])
            debug_dir.mkdir(parents=True, exist_ok=True)
            if (debug_dir / "www_upwork_com.png").exists():
                (debug_dir / "upwork_homepage.png").write_bytes((debug_dir / "www_upwork_com.png").read_bytes())
            target_html_path = debug_dir / "upwork_target.html"
            target_html_path.write_text(html_text, encoding="utf-8")
            target_png_src = debug_dir / "www_upwork_com.png"
            target_png_alt = debug_dir / "www_upwork_com_freelance_jobs_web_scraping.png"
            if target_png_alt.exists():
                (debug_dir / "upwork_target.png").write_bytes(target_png_alt.read_bytes())
            elif target_png_src.exists():
                (debug_dir / "upwork_target.png").write_bytes(target_png_src.read_bytes())

        text_length = len(_normalize_spaces(visible_text))
        cards_count = len(_extract_generic_html_leads(source, html_text)) if _is_generic_html_source(source) else 0
        combined_text = "\n".join(
            part for part in (target_navigation.get("final_url", ""), target_navigation.get("title", ""), html_text, visible_text) if part
        ).lower()
        login_required = _contains_any(combined_text, _LOGIN_HINTS) or _contains_any(
            str(target_navigation.get("final_url", "") or ""),
            _LOGIN_URL_HINTS,
        )
        captcha_or_challenge = _contains_any(combined_text, _CAPTCHA_HINTS) or _contains_any(combined_text, _CHALLENGE_HINTS)
        visible_order_cards = _has_visible_order_signals(source, html_text, visible_text, cards_count)
        empty_js_shell = _looks_like_empty_js_shell(
            html_text,
            visible_text,
            visible_order_cards=visible_order_cards,
            login_required=login_required,
            captcha_or_challenge=captcha_or_challenge,
        )
        useful_public_content = bool(target_navigation.get("browser_started") and visible_order_cards and not login_required and not captcha_or_challenge)
        recommendation, short_reason = _build_open_check_recommendation(
            transport_ok=bool(target_navigation.get("browser_started")),
            visible_order_cards=visible_order_cards,
            login_required=login_required,
            captcha_or_challenge=captcha_or_challenge,
            empty_js_shell=empty_js_shell,
        )
        target_result = _classify_target_result(
            {
                "captcha_or_challenge": captcha_or_challenge,
                "login_required": login_required,
                "visible_order_cards": visible_order_cards,
                "useful_public_content": useful_public_content,
                "empty_js_shell": empty_js_shell,
            }
        )
        final_recommendation = recommendation
        if target_result == "target_public_order_cards":
            final_recommendation = "browser_candidate=true"
        elif target_result == "target_login_required":
            final_recommendation = "keep_manual_later_login_required"
        elif target_result == "target_captcha_or_challenge":
            final_recommendation = "keep_manual_later_captcha_or_antibot"
        elif target_result == "target_empty_js_shell":
            final_recommendation = "disable_no_public_content"

        return {
            "source_id": source.id,
            "url": source.url,
            "final_url": str(target_navigation.get("final_url", "") or ""),
            "page_title": str(target_navigation.get("title", "") or ""),
            "transport_ok": bool(target_navigation.get("browser_started")),
            "html_length": int(target_navigation.get("html_length", 0) or 0),
            "text_length": text_length,
            "visible_order_cards": visible_order_cards,
            "login_required": login_required,
            "captcha_or_challenge": captcha_or_challenge,
            "empty_js_shell": empty_js_shell,
            "useful_public_content": useful_public_content,
            "recommendation": recommendation,
            "short_reason": short_reason,
            "status_code": target_navigation.get("status_code"),
            "error_type": target_navigation.get("error_type", "") or "",
            "failure_reason": target_navigation.get("failure_reason", "") or "",
            "proxy_mode": target_navigation.get("proxy_mode", "") or "",
            "proxy_enabled": bool(target_navigation.get("proxy_enabled")),
            "proxy_exit_ip": str(target_navigation.get("outbound_ip") or homepage_navigation.get("outbound_ip") or ""),
            "detected_country": _infer_country_from_locale(
                str(page_meta.get("locale") or page_meta.get("navigatorLanguage") or homepage_meta.get("locale") or "")
            ),
            "detected_timezone": str(page_meta.get("timezone", "") or homepage_meta.get("timezone", "") or ""),
            "detected_locale": str(page_meta.get("locale") or page_meta.get("navigatorLanguage") or homepage_meta.get("locale") or ""),
            "homepage_result": homepage_result,
            "target_result": target_result,
            "final_recommendation": final_recommendation,
        }

    navigation = _launch_browser_and_capture(
        source.url,
        settings,
        proxy_mode=proxy_mode,
        timeout_ms=15_000,
        delay_after_load_ms=1_500,
        launch_options=normalized_launch_options,
    )
    html_text = str(navigation.pop("_html_text", "") or "")
    visible_text = str(navigation.pop("_visible_text", "") or "")
    text_length = len(_normalize_spaces(visible_text))
    result: dict[str, Any] = {
        "source_id": source.id,
        "url": source.url,
        "final_url": navigation.get("final_url", "") or "",
        "page_title": navigation.get("title", "") or "",
        "transport_ok": bool(navigation.get("browser_started")),
        "html_length": int(navigation.get("html_length", 0) or 0),
        "text_length": text_length,
        "visible_order_cards": None,
        "login_required": False,
        "captcha_or_challenge": False,
        "empty_js_shell": False,
        "useful_public_content": False,
        "recommendation": "disable_no_public_content",
        "short_reason": "",
        "status_code": navigation.get("status_code"),
        "error_type": navigation.get("error_type", "") or "",
        "failure_reason": navigation.get("failure_reason", "") or "",
        "proxy_mode": navigation.get("proxy_mode", "") or "",
        "proxy_enabled": bool(navigation.get("proxy_enabled")),
    }

    if not result["transport_ok"]:
        result["short_reason"] = result["failure_reason"] or result["error_type"] or "browser_not_started"
        return result

    combined_text = "\n".join(
        part for part in (result["final_url"], result["page_title"], html_text, visible_text) if part
    ).lower()
    cards_count = len(_extract_generic_html_leads(source, html_text)) if _is_generic_html_source(source) else 0
    login_required = _contains_any(combined_text, _LOGIN_HINTS) or _contains_any(result["final_url"], _LOGIN_URL_HINTS)
    captcha_or_challenge = _contains_any(combined_text, _CAPTCHA_HINTS) or _contains_any(combined_text, _CHALLENGE_HINTS)
    visible_order_cards = _has_visible_order_signals(source, html_text, visible_text, cards_count)
    empty_js_shell = _looks_like_empty_js_shell(
        html_text,
        visible_text,
        visible_order_cards=visible_order_cards,
        login_required=login_required,
        captcha_or_challenge=captcha_or_challenge,
    )
    useful_public_content = bool(result["transport_ok"] and visible_order_cards and not login_required and not captcha_or_challenge)
    recommendation, short_reason = _build_open_check_recommendation(
        transport_ok=result["transport_ok"],
        visible_order_cards=visible_order_cards,
        login_required=login_required,
        captcha_or_challenge=captcha_or_challenge,
        empty_js_shell=empty_js_shell,
    )

    result.update(
        {
            "visible_order_cards": visible_order_cards,
            "login_required": login_required,
            "captcha_or_challenge": captcha_or_challenge,
            "empty_js_shell": empty_js_shell,
            "useful_public_content": useful_public_content,
            "recommendation": recommendation,
            "short_reason": short_reason,
        }
    )
    return result
