"""SQLite cache for FRED curves, option skew snapshots, audit runs, and 2-per-user brief quota."""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Optional

from sqlalchemy import Column, DateTime, Integer, String, Text, create_engine, func
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from app.config import PROJECT_ROOT, get_settings


class Base(DeclarativeBase):
    pass


class CacheRow(Base):
    __tablename__ = "market_cache"

    key = Column(String(48), primary_key=True)
    updated_at = Column(DateTime(timezone=True), nullable=False)
    payload_json = Column(Text, nullable=False)


class AuditRow(Base):
    __tablename__ = "cds_run_audit"

    run_id = Column(String(36), primary_key=True)
    ticker = Column(String(16), nullable=False, index=True)
    created_at = Column(DateTime(timezone=True), nullable=False)
    params_json = Column(Text, nullable=False)
    output_json = Column(Text, nullable=False)


class BriefUsageRow(Base):
    __tablename__ = "brief_usage"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_hash = Column(String(64), nullable=False, index=True)
    ticker = Column(String(16), nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False, index=True)


def _resolve_db_url(raw_url: str) -> str:
    if raw_url.startswith("sqlite:///./"):
        rel = raw_url[len("sqlite:///./") :]
        abs_path = (PROJECT_ROOT / rel).resolve()
        abs_path.parent.mkdir(parents=True, exist_ok=True)
        return f"sqlite:///{abs_path}"
    if raw_url.startswith("sqlite:////"):
        abs_path = Path(raw_url[len("sqlite:///") :])
        abs_path.parent.mkdir(parents=True, exist_ok=True)
    return raw_url


def _get_session_factory():
    settings = get_settings()
    engine = create_engine(_resolve_db_url(settings.database_url), future=True)
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine, expire_on_commit=False)


def save_cache(key: str, payload: Dict[str, Any]) -> None:
    SessionLocal = _get_session_factory()
    with SessionLocal() as db:
        row = db.get(CacheRow, key)
        now = datetime.now(timezone.utc)
        if row is None:
            db.add(CacheRow(key=key, updated_at=now, payload_json=json.dumps(payload)))
        else:
            row.updated_at = now
            row.payload_json = json.dumps(payload)
        db.commit()


def load_cache(key: str, max_age_hours: int = 24) -> Optional[Dict[str, Any]]:
    SessionLocal = _get_session_factory()
    with SessionLocal() as db:
        row = db.get(CacheRow, key)
        if row is None:
            return None
        updated = row.updated_at
        if updated.tzinfo is None:
            updated = updated.replace(tzinfo=timezone.utc)
        if (datetime.now(timezone.utc) - updated).total_seconds() / 3600.0 > max_age_hours:
            return None
        return json.loads(row.payload_json)


def log_audit_run(ticker: str, params: Dict[str, Any], output: Dict[str, Any]) -> str:
    run_id = str(uuid.uuid4())
    SessionLocal = _get_session_factory()
    with SessionLocal() as db:
        db.add(
            AuditRow(
                run_id=run_id,
                ticker=ticker,
                created_at=datetime.now(timezone.utc),
                params_json=json.dumps(params),
                output_json=json.dumps(output),
            )
        )
        db.commit()
    return run_id


def check_brief_quota(
    user_hash: str,
    max_per_user: int = 2,
    daily_global_cap: int = 20,
) -> Dict[str, Any]:
    SessionLocal = _get_session_factory()
    now = datetime.now(timezone.utc)
    day_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    with SessionLocal() as db:
        user_used = (
            db.query(func.count(BriefUsageRow.id))
            .filter(BriefUsageRow.user_hash == user_hash)
            .scalar()
            or 0
        )
        global_today = (
            db.query(func.count(BriefUsageRow.id))
            .filter(BriefUsageRow.created_at >= day_start)
            .scalar()
            or 0
        )
    if user_used >= max_per_user:
        return {
            "allowed": False,
            "used": int(user_used),
            "limit": max_per_user,
            "remaining": 0,
            "reason": f"Usage limit reached ({user_used} of {max_per_user} briefs used).",
        }
    if global_today >= daily_global_cap:
        return {
            "allowed": False,
            "used": int(user_used),
            "limit": max_per_user,
            "remaining": 0,
            "reason": "Daily global generation limit reached. Please try again tomorrow.",
        }
    return {
        "allowed": True,
        "used": int(user_used),
        "limit": max_per_user,
        "remaining": max(0, max_per_user - int(user_used)),
        "reason": "",
    }


def record_brief_usage(user_hash: str, ticker: str) -> None:
    SessionLocal = _get_session_factory()
    with SessionLocal() as db:
        db.add(
            BriefUsageRow(
                user_hash=user_hash,
                ticker=ticker,
                created_at=datetime.now(timezone.utc),
            )
        )
        db.commit()
