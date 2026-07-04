from __future__ import annotations

import json
import socket
from datetime import datetime, timezone
from contextlib import contextmanager
from typing import Any, Iterable, Mapping
from urllib import error, parse, request

from models import Lead

try:
    import socks
except ImportError:
    socks = None

_PROXY_TYPES = {
    "socks5": getattr(socks, "SOCKS5", None),
    "socks4": getattr(socks, "SOCKS4", None),
    "http": getattr(socks, "HTTP", None),
}
_MAX_TEXT_LENGTH = 3800


@contextmanager
def _patched_socket_for_proxy(proxy_config: Mapping[str, Any] | None):
    if not proxy_config or not proxy_config.get("enabled") or socks is None:
        yield
        return

    proxy_type = _PROXY_TYPES.get(str(proxy_config.get("type", "")).lower())
    if proxy_type is None:
        yield
        return

    original_socket = socket.socket
    socks.set_default_proxy(
        proxy_type,
        str(proxy_config.get("host")),
        int(proxy_config.get("port")),
        True,
        proxy_config.get("username") or None,
        proxy_config.get("password") or None,
    )
    socket.socket = socks.socksocket
    try:
        yield
    finally:
        socket.socket = original_socket
        socks.set_default_proxy()


def _call_bot_api(
    token: str,
    method: str,
    *,
    payload: Mapping[str, Any] | None = None,
    timeout: int = 20,
    proxy_config: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    url = f"https://api.telegram.org/bot{token}/{method}"
    encoded_payload = None
    headers = {}

    if payload is not None:
        encoded_payload = parse.urlencode(
            {key: value for key, value in payload.items() if value is not None}
        ).encode("utf-8")
        headers["Content-Type"] = "application/x-www-form-urlencoded"

    api_request = request.Request(url, data=encoded_payload, headers=headers, method="POST")
    with _patched_socket_for_proxy(proxy_config):
        with request.urlopen(api_request, timeout=timeout) as response:
            response_body = response.read().decode("utf-8")

    decoded = json.loads(response_body)
    if not isinstance(decoded, dict):
        raise ValueError("bot_api_invalid_response")
    return decoded


def _trim_text(value: str, limit: int = 500) -> str:
    text = " ".join((value or "").split())
    if len(text) <= limit:
        return text
    return text[: limit - 3].rstrip() + "..."


def format_lead(lead: Lead) -> str:
    published = lead.published_at.isoformat() if lead.published_at is not None else "unknown"
    budget = lead.budget or (
        f"${lead.budget_usd_estimate:.0f}" if lead.budget_usd_estimate is not None else "not specified"
    )
    reasons = ", ".join(lead.reasons[:4]) if lead.reasons else "none"
    risks = ", ".join(lead.risk_flags) if lead.risk_flags else "none"
    body = _trim_text(lead.text or lead.title, 700)
    message = (
        f"Score: {int(round(lead.score))}\n"
        f"Source: {lead.source_title or lead.source_id}\n"
        f"Published: {published}\n"
        f"Budget: {budget}\n\n"
        f"{body}\n\n"
        f"Why it fits: {reasons}\n"
        f"Risks: {risks}\n"
        f"Link: {lead.url or 'n/a'}"
    )
    return message[:_MAX_TEXT_LENGTH]


def send_digest(leads: Iterable[Lead], settings: Mapping[str, Any]) -> dict[str, Any]:
    token = str(settings.get("telegram_bot_token", "")).strip()
    chat_id = str(settings.get("telegram_chat_id", "")).strip()
    timeout = int(settings.get("request_timeout_seconds", 20))
    proxy_config = dict(settings.get("telegram", {}).get("proxy", {}))
    lead_list = list(leads)

    if not token:
        raise ValueError("bot_token_missing")
    if not chat_id:
        raise ValueError("chat_id_missing")
    if not lead_list:
        return {"messages_sent": 0, "leads_sent": 0}

    header = (
        f"RadarBot digest\n"
        f"UTC: {datetime.now(timezone.utc).replace(microsecond=0).isoformat()}\n"
        f"Items: {len(lead_list)}"
    )

    sent_messages = 0
    for message_text in [header, *(format_lead(lead) for lead in lead_list)]:
        response = _call_bot_api(
            token,
            "sendMessage",
            payload={
                "chat_id": chat_id,
                "text": message_text,
                "disable_web_page_preview": "true",
            },
            timeout=timeout,
            proxy_config=proxy_config,
        )
        if not response.get("ok"):
            raise ValueError(f"send_digest_rejected:{response.get('error_code', 'unknown')}")
        sent_messages += 1

    return {
        "messages_sent": sent_messages,
        "leads_sent": len(lead_list),
    }


def get_bot_diagnostics(settings: Mapping[str, Any]) -> dict[str, Any]:
    token = str(settings.get("telegram_bot_token", "")).strip()
    chat_id = str(settings.get("telegram_chat_id", "")).strip()
    timeout = int(settings.get("request_timeout_seconds", 20))
    proxy_config = dict(settings.get("telegram", {}).get("proxy", {}))
    diagnostics = {
        "token_present": bool(token),
        "chat_id_present": bool(chat_id),
        "bot_api_ok": False,
        "test_send_ok": False,
        "bot_username": "",
        "proxy_requested": bool(proxy_config.get("requested", False)),
        "proxy_configured": bool(proxy_config.get("enabled", False)),
        "error_code": "",
        "result": "blocked",
    }

    if not diagnostics["token_present"]:
        diagnostics["error_code"] = "bot_token_missing"
        return diagnostics
    if not diagnostics["chat_id_present"]:
        diagnostics["error_code"] = "chat_id_missing"
        return diagnostics

    try:
        get_me_response = _call_bot_api(
            token,
            "getMe",
            timeout=timeout,
            proxy_config=proxy_config,
        )
    except error.HTTPError as exc:
        diagnostics["error_code"] = f"bot_api_http_error:{exc.code}"
        return diagnostics
    except error.URLError as exc:
        reason = exc.reason.__class__.__name__ if getattr(exc, "reason", None) else "URLError"
        diagnostics["error_code"] = f"bot_api_network_error:{reason}"
        return diagnostics
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        diagnostics["error_code"] = f"bot_api_failed:{exc.__class__.__name__}"
        return diagnostics

    if not get_me_response.get("ok"):
        diagnostics["error_code"] = f"bot_api_rejected:{get_me_response.get('error_code', 'unknown')}"
        return diagnostics

    result_payload = get_me_response.get("result", {})
    if isinstance(result_payload, dict):
        diagnostics["bot_username"] = str(result_payload.get("username", "")).strip()
    diagnostics["bot_api_ok"] = True

    test_message = (
        "RadarBot bot-check\n"
        f"UTC: {datetime.now(timezone.utc).replace(microsecond=0).isoformat()}"
    )

    try:
        send_response = _call_bot_api(
            token,
            "sendMessage",
            payload={
                "chat_id": chat_id,
                "text": test_message,
                "disable_web_page_preview": "true",
            },
            timeout=timeout,
            proxy_config=proxy_config,
        )
    except error.HTTPError as exc:
        diagnostics["error_code"] = f"test_send_http_error:{exc.code}"
        return diagnostics
    except error.URLError as exc:
        reason = exc.reason.__class__.__name__ if getattr(exc, "reason", None) else "URLError"
        diagnostics["error_code"] = f"test_send_network_error:{reason}"
        return diagnostics
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        diagnostics["error_code"] = f"test_send_failed:{exc.__class__.__name__}"
        return diagnostics

    if not send_response.get("ok"):
        diagnostics["error_code"] = f"test_send_rejected:{send_response.get('error_code', 'unknown')}"
        return diagnostics

    diagnostics["test_send_ok"] = True
    diagnostics["result"] = "ready"
    return diagnostics
