from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Mapping, Optional

LEAD_STATUSES = (
    "new",
    "sent",
    "interesting",
    "trash",
    "duplicate",
    "rejected",
    "too_frontend",
    "low_budget",
    "skipped",
)


def _as_string_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, list):
        return [str(item) for item in value if str(item).strip()]
    if isinstance(value, tuple):
        return [str(item) for item in value if str(item).strip()]
    text = str(value).strip()
    return [text] if text else []


def _as_dict(value: Any) -> dict[str, Any]:
    if isinstance(value, Mapping):
        return {str(key): item for key, item in value.items()}
    return {}


def _as_datetime(value: Any) -> Optional[datetime]:
    if value in (None, ""):
        return None
    if isinstance(value, datetime):
        return value
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        try:
            return datetime.fromisoformat(text)
        except ValueError:
            return None
    return None


def _as_float(value: Any) -> Optional[float]:
    if value in (None, ""):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _as_int(value: Any) -> Optional[int]:
    if value in (None, ""):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


@dataclass(slots=True)
class SourceAccess:
    telethon: bool = False
    public_fallback: bool = False

    @classmethod
    def from_value(cls, value: Any) -> "SourceAccess":
        payload = _as_dict(value)
        return cls(
            telethon=bool(payload.get("telethon", False)),
            public_fallback=bool(payload.get("public_fallback", False)),
        )


@dataclass(slots=True)
class RadarSource:
    id: str
    source_kind: str = ""
    source_type: str = ""
    parser_type: str = ""
    title: str = ""
    name: str = ""
    url: str = ""
    public_url: str = ""
    handle: str = ""
    telegram_username: str = ""
    priority: str = ""
    enabled: bool = True
    min_score: Optional[float] = None
    max_items_per_day: Optional[int] = None
    tags: list[str] = field(default_factory=list)
    notes: str = ""
    query: str = ""
    access: SourceAccess = field(default_factory=SourceAccess)
    raw_config: dict[str, Any] = field(default_factory=dict)

    @property
    def display_title(self) -> str:
        return self.title or self.name or self.id

    @classmethod
    def from_dict(cls, payload: Mapping[str, Any], *, source_kind: str = "") -> "RadarSource":
        data = _as_dict(payload)
        parser_type = str(
            data.get("parser_type") or data.get("parser") or data.get("type") or source_kind
        ).strip()
        source_type = str(data.get("type") or parser_type or source_kind).strip()
        return cls(
            id=str(data.get("id", "")).strip(),
            source_kind=source_kind or str(data.get("source_kind", "")).strip(),
            source_type=source_type,
            parser_type=parser_type,
            title=str(data.get("title", "")).strip(),
            name=str(data.get("name", "")).strip(),
            url=str(data.get("url", "")).strip(),
            public_url=str(data.get("public_url", "")).strip(),
            handle=str(data.get("handle", "")).strip(),
            telegram_username=str(data.get("telegram_username", "")).strip(),
            priority=str(data.get("priority", "")).strip(),
            enabled=bool(data.get("enabled", True)),
            min_score=_as_float(data.get("min_score")),
            max_items_per_day=_as_int(data.get("max_items_per_day", data.get("max_items_per_run"))),
            tags=_as_string_list(data.get("tags")),
            notes=str(data.get("notes", "")).strip(),
            query=str(data.get("query", "")).strip(),
            access=SourceAccess.from_value(data.get("access")),
            raw_config=data,
        )


@dataclass(slots=True)
class Lead:
    id: Optional[int] = None
    source_id: str = ""
    source_type: str = ""
    source_priority: str = ""
    source_title: str = ""
    title: str = ""
    text: str = ""
    url: str = ""
    author: str = ""
    published_at: Optional[datetime] = None
    budget: str = ""
    budget_usd_estimate: Optional[float] = None
    score: float = 0.0
    matched_keywords: list[str] = field(default_factory=list)
    reasons: list[str] = field(default_factory=list)
    risk_flags: list[str] = field(default_factory=list)
    contact_signals: list[str] = field(default_factory=list)
    contactability: str = "unknown"
    actionability_bonus: int = 0
    actionability_reasons: list[str] = field(default_factory=list)
    status: str = "new"
    review_band: str = "manual_review"
    task_archetypes: list[str] = field(default_factory=list)
    url_hash: str = ""
    text_hash: str = ""
    raw_payload: dict[str, Any] = field(default_factory=dict)
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None
    sent_at: Optional[datetime] = None

    @classmethod
    def from_payload(
        cls,
        payload: Mapping[str, Any],
        *,
        source: Optional[RadarSource] = None,
    ) -> "Lead":
        data = _as_dict(payload)
        raw_payload = _as_dict(data.get("raw_payload")) or data
        contact_analysis = _as_dict(raw_payload.get("contact_analysis"))
        source_id = str(data.get("source_id", "")).strip()
        source_type = str(data.get("source_type", "")).strip()
        source_priority = str(data.get("source_priority", "")).strip()
        source_title = str(data.get("source_title", "")).strip()

        if source is not None:
            source_id = source_id or source.id
            source_type = source_type or source.parser_type or source.source_type
            source_priority = source_priority or source.priority
            source_title = source_title or source.display_title

        status = str(data.get("status", "new")).strip() or "new"
        if status not in LEAD_STATUSES:
            status = "new"

        return cls(
            id=_as_int(data.get("id")),
            source_id=source_id,
            source_type=source_type,
            source_priority=source_priority,
            source_title=source_title,
            title=str(data.get("title", "")).strip(),
            text=str(data.get("text", "")).strip(),
            url=str(data.get("url", "")).strip(),
            author=str(data.get("author", "")).strip(),
            published_at=_as_datetime(data.get("published_at")),
            budget=str(data.get("budget", "")).strip(),
            budget_usd_estimate=_as_float(data.get("budget_usd_estimate")),
            score=float(data.get("score", 0.0) or 0.0),
            matched_keywords=_as_string_list(data.get("matched_keywords")),
            reasons=_as_string_list(data.get("reasons")),
            risk_flags=_as_string_list(data.get("risk_flags")),
            contact_signals=_as_string_list(
                data.get("contact_signals") or contact_analysis.get("contact_signals")
            ),
            contactability=str(
                data.get("contactability") or contact_analysis.get("contactability") or "unknown"
            ).strip() or "unknown",
            actionability_bonus=_as_int(
                data.get("actionability_bonus", contact_analysis.get("actionability_bonus"))
            ) or 0,
            actionability_reasons=_as_string_list(
                data.get("actionability_reasons") or contact_analysis.get("actionability_reasons")
            ),
            status=status,
            review_band=str(
                data.get("review_band") or raw_payload.get("review_band") or "manual_review"
            ).strip() or "manual_review",
            task_archetypes=_as_string_list(
                data.get("task_archetypes") or raw_payload.get("task_archetypes")
            ),
            url_hash=str(data.get("url_hash", "")).strip(),
            text_hash=str(data.get("text_hash", "")).strip(),
            raw_payload=raw_payload,
            created_at=_as_datetime(data.get("created_at")),
            updated_at=_as_datetime(data.get("updated_at")),
            sent_at=_as_datetime(data.get("sent_at")),
        )
