from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Optional

from config import DB_PATH as DEFAULT_DB_PATH
from models import Lead


def _resolve_db_path(db_path: Optional[str | Path] = None) -> Path:
    path = Path(db_path) if db_path is not None else Path(DEFAULT_DB_PATH)
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def get_connection(db_path: Optional[str | Path] = None) -> sqlite3.Connection:
    connection = sqlite3.connect(_resolve_db_path(db_path))
    connection.row_factory = sqlite3.Row
    return connection


def _utcnow() -> datetime:
    return datetime.utcnow().replace(microsecond=0)


def _dump_json(value: Any) -> str:
    return json.dumps(value if value is not None else [], ensure_ascii=False)


def _load_json_list(value: Any) -> list[str]:
    if value in (None, ""):
        return []
    try:
        loaded = json.loads(value)
    except (TypeError, json.JSONDecodeError):
        return []
    if isinstance(loaded, list):
        return [str(item) for item in loaded if str(item).strip()]
    return []


def _load_json_array(value: Any) -> list[Any]:
    if value in (None, ""):
        return []
    try:
        loaded = json.loads(value)
    except (TypeError, json.JSONDecodeError):
        return []
    return loaded if isinstance(loaded, list) else []


def _load_json_dict(value: Any) -> dict[str, Any]:
    if value in (None, ""):
        return {}
    try:
        loaded = json.loads(value)
    except (TypeError, json.JSONDecodeError):
        return {}
    if isinstance(loaded, dict):
        return {str(key): item for key, item in loaded.items()}
    return {}


def _ensure_column(
    connection: sqlite3.Connection,
    table_name: str,
    column_name: str,
    column_sql: str,
) -> None:
    columns = {
        str(row["name"])
        for row in connection.execute(f"PRAGMA table_info({table_name})").fetchall()
    }
    if column_name not in columns:
        connection.execute(f"ALTER TABLE {table_name} ADD COLUMN {column_sql}")


def _to_iso(value: Optional[datetime]) -> Optional[str]:
    return value.isoformat() if value is not None else None


def _db_size_bytes(db_path: Optional[str | Path] = None) -> int:
    path = _resolve_db_path(db_path)
    return path.stat().st_size if path.exists() else 0


def _format_cutoff(days: int, *, now: datetime) -> str:
    normalized_days = max(0, int(days))
    return (now - timedelta(days=normalized_days)).isoformat()


def _chunked(values: list[int], *, size: int = 500) -> list[list[int]]:
    return [values[index:index + size] for index in range(0, len(values), size)]


def _select_ids(
    connection: sqlite3.Connection,
    query: str,
    parameters: tuple[Any, ...],
    excluded_ids: set[int],
) -> list[int]:
    rows = connection.execute(query, parameters).fetchall()
    selected: list[int] = []
    for row in rows:
        lead_id = int(row["id"])
        if lead_id in excluded_ids:
            continue
        selected.append(lead_id)
    return selected


def _lead_to_record(lead: Lead) -> dict[str, Any]:
    raw_payload = {
        **lead.raw_payload,
        "review_band": lead.review_band,
        "task_archetypes": list(lead.task_archetypes),
    }
    return {
        "source_id": lead.source_id,
        "source_type": lead.source_type,
        "source_priority": lead.source_priority,
        "source_title": lead.source_title,
        "title": lead.title,
        "text": lead.text,
        "url": lead.url,
        "author": lead.author,
        "published_at": _to_iso(lead.published_at),
        "budget": lead.budget,
        "budget_usd_estimate": lead.budget_usd_estimate,
        "score": lead.score,
        "matched_keywords_json": _dump_json(lead.matched_keywords),
        "reasons_json": _dump_json(lead.reasons),
        "risk_flags_json": _dump_json(lead.risk_flags),
        "status": lead.status,
        "url_hash": lead.url_hash,
        "text_hash": lead.text_hash,
        "raw_payload_json": _dump_json(raw_payload),
        "created_at": _to_iso(lead.created_at),
        "updated_at": _to_iso(lead.updated_at),
        "sent_at": _to_iso(lead.sent_at),
    }


def _row_to_lead(row: sqlite3.Row) -> Lead:
    payload = dict(row)
    payload["matched_keywords"] = _load_json_list(payload.pop("matched_keywords_json", None))
    payload["reasons"] = _load_json_list(payload.pop("reasons_json", None))
    payload["risk_flags"] = _load_json_list(payload.pop("risk_flags_json", None))
    payload["raw_payload"] = _load_json_dict(payload.pop("raw_payload_json", None))
    return Lead.from_payload(payload)


def init_db(db_path: Optional[str | Path] = None) -> None:
    with get_connection(db_path) as connection:
        connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS leads (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                source_id TEXT NOT NULL,
                source_type TEXT,
                source_priority TEXT,
                source_title TEXT,
                title TEXT,
                text TEXT,
                url TEXT,
                author TEXT,
                published_at TEXT,
                budget TEXT,
                budget_usd_estimate REAL,
                score REAL DEFAULT 0,
                matched_keywords_json TEXT NOT NULL DEFAULT '[]',
                reasons_json TEXT NOT NULL DEFAULT '[]',
                risk_flags_json TEXT NOT NULL DEFAULT '[]',
                status TEXT NOT NULL DEFAULT 'new',
                url_hash TEXT,
                text_hash TEXT,
                raw_payload_json TEXT NOT NULL DEFAULT '{}',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                sent_at TEXT
            );

            CREATE INDEX IF NOT EXISTS idx_leads_source_id ON leads(source_id);
            CREATE INDEX IF NOT EXISTS idx_leads_status ON leads(status);
            CREATE INDEX IF NOT EXISTS idx_leads_url_hash ON leads(url_hash);
            CREATE INDEX IF NOT EXISTS idx_leads_text_hash ON leads(text_hash);
            CREATE INDEX IF NOT EXISTS idx_leads_score ON leads(score);
            CREATE INDEX IF NOT EXISTS idx_leads_published_at ON leads(published_at);
            CREATE INDEX IF NOT EXISTS idx_leads_created_at ON leads(created_at);
            CREATE INDEX IF NOT EXISTS idx_leads_updated_at ON leads(updated_at);
            CREATE INDEX IF NOT EXISTS idx_leads_sent_at ON leads(sent_at);

            CREATE TABLE IF NOT EXISTS scan_runs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                started_at TEXT NOT NULL,
                finished_at TEXT,
                status TEXT NOT NULL,
                sources_total INTEGER NOT NULL DEFAULT 0,
                sources_checked INTEGER NOT NULL DEFAULT 0,
                sources_failed INTEGER NOT NULL DEFAULT 0,
                leads_seen INTEGER NOT NULL DEFAULT 0,
                leads_new INTEGER NOT NULL DEFAULT 0,
                leads_duplicate INTEGER NOT NULL DEFAULT 0,
                leads_rejected INTEGER NOT NULL DEFAULT 0,
                leads_sent INTEGER NOT NULL DEFAULT 0,
                errors_json TEXT NOT NULL DEFAULT '[]',
                source_stats_json TEXT NOT NULL DEFAULT '[]'
            );

            CREATE INDEX IF NOT EXISTS idx_scan_runs_started_at ON scan_runs(started_at);
            CREATE INDEX IF NOT EXISTS idx_scan_runs_finished_at ON scan_runs(finished_at);
            CREATE INDEX IF NOT EXISTS idx_scan_runs_status ON scan_runs(status);
            """
        )
        _ensure_column(
            connection,
            "scan_runs",
            "source_stats_json",
            "source_stats_json TEXT NOT NULL DEFAULT '[]'",
        )


def save_lead(lead: Lead, db_path: Optional[str | Path] = None) -> Lead:
    now = _utcnow()
    if lead.created_at is None:
        lead.created_at = now
    lead.updated_at = now

    record = _lead_to_record(lead)

    with get_connection(db_path) as connection:
        if lead.id is None:
            cursor = connection.execute(
                """
                INSERT INTO leads (
                    source_id,
                    source_type,
                    source_priority,
                    source_title,
                    title,
                    text,
                    url,
                    author,
                    published_at,
                    budget,
                    budget_usd_estimate,
                    score,
                    matched_keywords_json,
                    reasons_json,
                    risk_flags_json,
                    status,
                    url_hash,
                    text_hash,
                    raw_payload_json,
                    created_at,
                    updated_at,
                    sent_at
                ) VALUES (
                    :source_id,
                    :source_type,
                    :source_priority,
                    :source_title,
                    :title,
                    :text,
                    :url,
                    :author,
                    :published_at,
                    :budget,
                    :budget_usd_estimate,
                    :score,
                    :matched_keywords_json,
                    :reasons_json,
                    :risk_flags_json,
                    :status,
                    :url_hash,
                    :text_hash,
                    :raw_payload_json,
                    :created_at,
                    :updated_at,
                    :sent_at
                )
                """,
                record,
            )
            lead.id = int(cursor.lastrowid)
        else:
            record["id"] = lead.id
            connection.execute(
                """
                UPDATE leads
                SET
                    source_id = :source_id,
                    source_type = :source_type,
                    source_priority = :source_priority,
                    source_title = :source_title,
                    title = :title,
                    text = :text,
                    url = :url,
                    author = :author,
                    published_at = :published_at,
                    budget = :budget,
                    budget_usd_estimate = :budget_usd_estimate,
                    score = :score,
                    matched_keywords_json = :matched_keywords_json,
                    reasons_json = :reasons_json,
                    risk_flags_json = :risk_flags_json,
                    status = :status,
                    url_hash = :url_hash,
                    text_hash = :text_hash,
                    raw_payload_json = :raw_payload_json,
                    created_at = :created_at,
                    updated_at = :updated_at,
                    sent_at = :sent_at
                WHERE id = :id
                """,
                record,
            )

    return lead


def mark_leads_sent(
    leads: list[Lead],
    db_path: Optional[str | Path] = None,
    *,
    sent_at: Optional[datetime] = None,
) -> int:
    targets = [lead for lead in leads if lead.id is not None]
    if not targets:
        return 0

    timestamp = sent_at or _utcnow()
    sent_iso = timestamp.isoformat()
    lead_ids = [int(lead.id) for lead in targets if lead.id is not None]
    placeholders = ", ".join("?" for _ in lead_ids)

    with get_connection(db_path) as connection:
        connection.execute(
            f"""
            UPDATE leads
            SET
                status = 'sent',
                sent_at = ?,
                updated_at = ?
            WHERE id IN ({placeholders})
            """,
            (sent_iso, sent_iso, *lead_ids),
        )

    for lead in targets:
        lead.status = "sent"
        lead.sent_at = timestamp
        lead.updated_at = timestamp

    return len(targets)


def get_lead(lead_id: int, db_path: Optional[str | Path] = None) -> Optional[Lead]:
    with get_connection(db_path) as connection:
        row = connection.execute("SELECT * FROM leads WHERE id = ?", (lead_id,)).fetchone()
    return _row_to_lead(row) if row is not None else None


def find_existing_lead(
    *,
    url_hash: str = "",
    text_hash: str = "",
    db_path: Optional[str | Path] = None,
) -> Optional[Lead]:
    predicates: list[str] = []
    parameters: list[Any] = []

    if url_hash:
        predicates.append("url_hash = ?")
        parameters.append(url_hash)
    if text_hash:
        predicates.append("text_hash = ?")
        parameters.append(text_hash)

    if not predicates:
        return None

    where_clause = " OR ".join(predicates)
    query = f"SELECT * FROM leads WHERE {where_clause} ORDER BY id ASC LIMIT 1"

    with get_connection(db_path) as connection:
        row = connection.execute(query, tuple(parameters)).fetchone()
    return _row_to_lead(row) if row is not None else None


def create_scan_run(
    *,
    status: str = "running",
    started_at: Optional[datetime] = None,
    sources_total: int = 0,
    db_path: Optional[str | Path] = None,
) -> int:
    started = started_at or _utcnow()
    with get_connection(db_path) as connection:
        cursor = connection.execute(
            """
            INSERT INTO scan_runs (
                started_at,
                status,
                sources_total,
                sources_checked,
                sources_failed,
                leads_seen,
                leads_new,
                leads_duplicate,
                leads_rejected,
                leads_sent,
                errors_json,
                source_stats_json
            ) VALUES (?, ?, ?, 0, 0, 0, 0, 0, 0, 0, '[]', '[]')
            """,
            (started.isoformat(), status, sources_total),
        )
        return int(cursor.lastrowid)


def finalize_scan_run(
    run_id: int,
    *,
    status: str,
    finished_at: Optional[datetime] = None,
    sources_checked: int = 0,
    sources_failed: int = 0,
    leads_seen: int = 0,
    leads_new: int = 0,
    leads_duplicate: int = 0,
    leads_rejected: int = 0,
    leads_sent: int = 0,
    errors: Optional[list[Any]] = None,
    source_stats: Optional[list[Any]] = None,
    db_path: Optional[str | Path] = None,
) -> None:
    finished = finished_at or _utcnow()
    with get_connection(db_path) as connection:
        connection.execute(
            """
            UPDATE scan_runs
            SET
                finished_at = ?,
                status = ?,
                sources_checked = ?,
                sources_failed = ?,
                leads_seen = ?,
                leads_new = ?,
                leads_duplicate = ?,
                leads_rejected = ?,
                leads_sent = ?,
                errors_json = ?,
                source_stats_json = ?
            WHERE id = ?
            """,
            (
                finished.isoformat(),
                status,
                sources_checked,
                sources_failed,
                leads_seen,
                leads_new,
                leads_duplicate,
                leads_rejected,
                leads_sent,
                _dump_json(errors if errors is not None else []),
                _dump_json(source_stats if source_stats is not None else []),
                run_id,
            ),
        )


def get_latest_scan_run(db_path: Optional[str | Path] = None) -> Optional[dict[str, Any]]:
    with get_connection(db_path) as connection:
        row = connection.execute("SELECT * FROM scan_runs ORDER BY id DESC LIMIT 1").fetchone()

    if row is None:
        return None

    payload = dict(row)
    payload["errors"] = _load_json_array(payload.pop("errors_json", None))
    payload["source_stats"] = _load_json_array(payload.pop("source_stats_json", None))
    return payload


def cleanup_database(
    cleanup_config: dict[str, Any],
    *,
    db_path: Optional[str | Path] = None,
    dry_run: bool = False,
    vacuum: bool = False,
) -> dict[str, Any]:
    now = _utcnow()
    keep_recent_cutoff = _format_cutoff(int(cleanup_config.get("keep_recent_days", 3) or 3), now=now)
    duplicate_cutoff = _format_cutoff(int(cleanup_config.get("duplicate_days", 7) or 7), now=now)
    rejected_cutoff = _format_cutoff(int(cleanup_config.get("rejected_days", 7) or 7), now=now)
    skipped_cutoff = _format_cutoff(int(cleanup_config.get("skipped_days", 7) or 7), now=now)
    low_budget_cutoff = _format_cutoff(int(cleanup_config.get("low_budget_days", 7) or 7), now=now)
    low_score_cutoff = _format_cutoff(int(cleanup_config.get("low_score_days", 7) or 7), now=now)
    mid_score_cutoff = _format_cutoff(int(cleanup_config.get("mid_score_days", 10) or 10), now=now)
    high_score_cutoff = _format_cutoff(int(cleanup_config.get("high_score_days", 20) or 20), now=now)
    sent_cutoff = _format_cutoff(int(cleanup_config.get("sent_days", 30) or 30), now=now)
    interesting_cutoff = _format_cutoff(int(cleanup_config.get("interesting_days", 45) or 45), now=now)
    scan_run_cutoff = _format_cutoff(int(cleanup_config.get("scan_run_days", 14) or 14), now=now)
    db_size_before = _db_size_bytes(db_path)

    deleted_by_rule: dict[str, int] = {}
    selected_ids: set[int] = set()
    excluded_statuses = (
        "duplicate",
        "rejected",
        "trash",
        "too_frontend",
        "skipped",
        "low_budget",
        "sent",
        "interesting",
    )
    lead_rules = (
        (
            "duplicate",
            """
            SELECT id
            FROM leads
            WHERE status = 'duplicate'
              AND COALESCE(updated_at, created_at) < ?
              AND created_at < ?
            """,
            (duplicate_cutoff, keep_recent_cutoff),
        ),
        (
            "rejected",
            """
            SELECT id
            FROM leads
            WHERE status = 'rejected'
              AND COALESCE(updated_at, created_at) < ?
              AND created_at < ?
            """,
            (rejected_cutoff, keep_recent_cutoff),
        ),
        (
            "trash",
            """
            SELECT id
            FROM leads
            WHERE status = 'trash'
              AND COALESCE(updated_at, created_at) < ?
              AND created_at < ?
            """,
            (rejected_cutoff, keep_recent_cutoff),
        ),
        (
            "too_frontend",
            """
            SELECT id
            FROM leads
            WHERE status = 'too_frontend'
              AND COALESCE(updated_at, created_at) < ?
              AND created_at < ?
            """,
            (rejected_cutoff, keep_recent_cutoff),
        ),
        (
            "skipped",
            """
            SELECT id
            FROM leads
            WHERE status = 'skipped'
              AND COALESCE(updated_at, created_at) < ?
              AND created_at < ?
            """,
            (skipped_cutoff, keep_recent_cutoff),
        ),
        (
            "low_budget",
            """
            SELECT id
            FROM leads
            WHERE status = 'low_budget'
              AND COALESCE(updated_at, created_at) < ?
              AND created_at < ?
            """,
            (low_budget_cutoff, keep_recent_cutoff),
        ),
        (
            "interesting",
            """
            SELECT id
            FROM leads
            WHERE status = 'interesting'
              AND COALESCE(updated_at, created_at) < ?
              AND created_at < ?
            """,
            (interesting_cutoff, keep_recent_cutoff),
        ),
        (
            "sent",
            """
            SELECT id
            FROM leads
            WHERE status = 'sent'
              AND COALESCE(sent_at, updated_at, created_at) < ?
              AND created_at < ?
            """,
            (sent_cutoff, keep_recent_cutoff),
        ),
        (
            "low_score_unsent",
            f"""
            SELECT id
            FROM leads
            WHERE sent_at IS NULL
              AND COALESCE(status, 'new') NOT IN ({", ".join("?" for _ in excluded_statuses)})
              AND score < 50
              AND COALESCE(updated_at, created_at) < ?
              AND created_at < ?
            """,
            (*excluded_statuses, low_score_cutoff, keep_recent_cutoff),
        ),
        (
            "mid_score_unsent",
            f"""
            SELECT id
            FROM leads
            WHERE sent_at IS NULL
              AND COALESCE(status, 'new') NOT IN ({", ".join("?" for _ in excluded_statuses)})
              AND score >= 50
              AND score < 70
              AND COALESCE(updated_at, created_at) < ?
              AND created_at < ?
            """,
            (*excluded_statuses, mid_score_cutoff, keep_recent_cutoff),
        ),
        (
            "high_score_unsent",
            f"""
            SELECT id
            FROM leads
            WHERE sent_at IS NULL
              AND COALESCE(status, 'new') NOT IN ({", ".join("?" for _ in excluded_statuses)})
              AND score >= 70
              AND COALESCE(updated_at, created_at) < ?
              AND created_at < ?
            """,
            (*excluded_statuses, high_score_cutoff, keep_recent_cutoff),
        ),
    )

    with get_connection(db_path) as connection:
        leads_before = int(connection.execute("SELECT COUNT(*) AS total FROM leads").fetchone()["total"])
        scan_runs_before = int(connection.execute("SELECT COUNT(*) AS total FROM scan_runs").fetchone()["total"])

        for rule_name, query, parameters in lead_rules:
            matched_ids = _select_ids(connection, query, tuple(parameters), selected_ids)
            deleted_by_rule[rule_name] = len(matched_ids)
            selected_ids.update(matched_ids)

        deleted_lead_ids = sorted(selected_ids)
        deleted_leads = len(deleted_lead_ids)
        deleted_scan_runs = int(
            connection.execute(
                """
                SELECT COUNT(*) AS total
                FROM scan_runs
                WHERE COALESCE(finished_at, started_at) < ?
                """,
                (scan_run_cutoff,),
            ).fetchone()["total"]
        )

        if not dry_run:
            for chunk in _chunked(deleted_lead_ids):
                placeholders = ", ".join("?" for _ in chunk)
                connection.execute(f"DELETE FROM leads WHERE id IN ({placeholders})", tuple(chunk))

            connection.execute(
                """
                DELETE FROM scan_runs
                WHERE COALESCE(finished_at, started_at) < ?
                """,
                (scan_run_cutoff,),
            )

        leads_remaining = leads_before - deleted_leads
        scan_runs_remaining = scan_runs_before - deleted_scan_runs

    vacuum_applied = False
    if vacuum and not dry_run:
        with get_connection(db_path) as connection:
            connection.execute("VACUUM")
        vacuum_applied = True

    db_size_after = _db_size_bytes(db_path)
    if dry_run:
        db_size_after = db_size_before

    return {
        "dry_run": dry_run,
        "vacuum_requested": vacuum,
        "vacuum_applied": vacuum_applied,
        "leads_before": leads_before,
        "leads_deleted": deleted_leads,
        "leads_remaining": leads_remaining,
        "deleted_by_rule": deleted_by_rule,
        "scan_runs_before": scan_runs_before,
        "scan_runs_deleted": deleted_scan_runs,
        "scan_runs_remaining": scan_runs_remaining,
        "db_size_before": db_size_before,
        "db_size_after": db_size_after,
    }


def reset_runtime_data(
    *,
    db_path: Optional[str | Path] = None,
    vacuum: bool = True,
) -> dict[str, Any]:
    runtime_tables = (
        "leads",
        "scan_runs",
        "lead_events",
        "source_errors",
        "seen_hashes",
    )
    path = _resolve_db_path(db_path)
    db_size_before = _db_size_bytes(path)

    with get_connection(path) as connection:
        tables_before = {
            str(row["name"])
            for row in connection.execute(
                """
                SELECT name
                FROM sqlite_master
                WHERE type = 'table' AND name NOT LIKE 'sqlite_%'
                """
            ).fetchall()
        }
        indexes_before = {
            str(row["name"])
            for row in connection.execute(
                """
                SELECT name
                FROM sqlite_master
                WHERE type = 'index' AND name NOT LIKE 'sqlite_%'
                """
            ).fetchall()
        }
        sqlite_sequence_before = {
            str(row["name"]): int(row["seq"])
            for row in connection.execute(
                """
                SELECT name, seq
                FROM sqlite_sequence
                """
            ).fetchall()
        } if "sqlite_sequence" in {
            str(row["name"])
            for row in connection.execute(
                """
                SELECT name
                FROM sqlite_master
                WHERE type = 'table'
                """
            ).fetchall()
        } else {}

        table_counts_before: dict[str, int | None] = {}
        cleared_tables: list[str] = []
        existing_runtime_tables: list[str] = []
        for table_name in runtime_tables:
            if table_name not in tables_before:
                table_counts_before[table_name] = None
                continue
            existing_runtime_tables.append(table_name)
            table_counts_before[table_name] = int(
                connection.execute(f"SELECT COUNT(*) AS total FROM {table_name}").fetchone()["total"]
            )
            connection.execute(f"DELETE FROM {table_name}")
            cleared_tables.append(table_name)

        sqlite_sequence_reset = False
        if sqlite_sequence_before:
            placeholders = ", ".join("?" for _ in existing_runtime_tables)
            if placeholders:
                connection.execute(
                    f"DELETE FROM sqlite_sequence WHERE name IN ({placeholders})",
                    tuple(existing_runtime_tables),
                )
                sqlite_sequence_reset = True

        tables_after = {
            str(row["name"])
            for row in connection.execute(
                """
                SELECT name
                FROM sqlite_master
                WHERE type = 'table' AND name NOT LIKE 'sqlite_%'
                """
            ).fetchall()
        }
        indexes_after_pre_vacuum = {
            str(row["name"])
            for row in connection.execute(
                """
                SELECT name
                FROM sqlite_master
                WHERE type = 'index' AND name NOT LIKE 'sqlite_%'
                """
            ).fetchall()
        }
        table_counts_after: dict[str, int | None] = {}
        for table_name in runtime_tables:
            if table_name not in tables_after:
                table_counts_after[table_name] = None
                continue
            table_counts_after[table_name] = int(
                connection.execute(f"SELECT COUNT(*) AS total FROM {table_name}").fetchone()["total"]
            )

    vacuum_applied = False
    if vacuum:
        with get_connection(path) as connection:
            connection.execute("VACUUM")
        vacuum_applied = True

    with get_connection(path) as connection:
        indexes_after = {
            str(row["name"])
            for row in connection.execute(
                """
                SELECT name
                FROM sqlite_master
                WHERE type = 'index' AND name NOT LIKE 'sqlite_%'
                """
            ).fetchall()
        }
        sqlite_sequence_after = {
            str(row["name"]): int(row["seq"])
            for row in connection.execute(
                """
                SELECT name, seq
                FROM sqlite_sequence
                """
            ).fetchall()
        } if "sqlite_sequence" in {
            str(row["name"])
            for row in connection.execute(
                """
                SELECT name
                FROM sqlite_master
                WHERE type = 'table'
                """
            ).fetchall()
        } else {}

    db_size_after = _db_size_bytes(path)
    return {
        "db_path": str(path),
        "db_size_before": db_size_before,
        "db_size_after": db_size_after,
        "tables_before": sorted(tables_before),
        "tables_after": sorted(tables_after),
        "cleared_tables": cleared_tables,
        "table_counts_before": table_counts_before,
        "table_counts_after": table_counts_after,
        "indexes_before": sorted(indexes_before),
        "indexes_after_pre_vacuum": sorted(indexes_after_pre_vacuum),
        "indexes_after": sorted(indexes_after),
        "indexes_preserved": indexes_before == indexes_after,
        "schema_preserved": tables_before == tables_after,
        "sqlite_sequence_before": sqlite_sequence_before,
        "sqlite_sequence_after": sqlite_sequence_after,
        "sqlite_sequence_reset": sqlite_sequence_reset,
        "vacuum_applied": vacuum_applied,
    }
