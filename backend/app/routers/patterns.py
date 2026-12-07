"""Discover AI pattern recognition, trends, and human review routes (F7)."""

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit import audited, write_audit
from app.database import get_db
from app.events import bus
from app.models import CaseTask, DetectedPattern, User
from app.patterns import _serialize_pattern, compute_monthly_trends, detect_and_store_patterns

router = APIRouter(prefix="/api/patterns", tags=["patterns"])


class PatternReviewRequest(BaseModel):
    action: str  # "validate" | "dismiss"
    target_case_id: int | None = None


@router.post("/run")
def run_pattern_detection(
    user: User = Depends(audited("patterns_run", "pattern")),
    db: Session = Depends(get_db),
) -> list[dict]:
    patterns = detect_and_store_patterns(db, user)
    db.commit()
    return patterns


@router.get("/trends")
def get_trends(
    user: User = Depends(audited("patterns_trends", "pattern")),
    db: Session = Depends(get_db),
) -> dict:
    return compute_monthly_trends(db, user)


@router.get("")
def list_patterns(
    status_filter: str = Query(default="active", pattern="^(active|unreviewed|validated|dismissed|all)$"),
    user: User = Depends(audited("patterns_list", "pattern")),
    db: Session = Depends(get_db),
) -> list[dict]:
    stmt = select(DetectedPattern).order_by(DetectedPattern.detected_at.desc()).limit(30)
    if user.role != "admin":
        stmt = stmt.where(DetectedPattern.agency_id == user.agency_id)
    rows = db.scalars(stmt).all()
    if not rows:
        patterns = detect_and_store_patterns(db, user)
        db.commit()
        return patterns

    if status_filter == "active":
        rows = [r for r in rows if r.status != "dismissed"]
    elif status_filter != "all":
        rows = [r for r in rows if r.status == status_filter]
    return [_serialize_pattern(r) for r in rows]


@router.post("/{pattern_id}/review")
def review_pattern(
    pattern_id: int,
    payload: PatternReviewRequest,
    user: User = Depends(audited("pattern_review", "pattern")),
    db: Session = Depends(get_db),
) -> dict:
    """Human Gate 3: analyst validates & promotes a pattern to Case Board, or dismisses it."""
    if payload.action not in ("validate", "dismiss"):
        raise HTTPException(status_code=422, detail="action must be 'validate' or 'dismiss'")

    row = db.get(DetectedPattern, pattern_id)
    if row is None:
        raise HTTPException(status_code=404, detail=f"no pattern with id {pattern_id}")
    if user.role != "admin" and row.agency_id not in (None, user.agency_id):
        raise HTTPException(status_code=403, detail="cannot review another agency's pattern")

    row.status = "validated" if payload.action == "validate" else "dismissed"
    row.reviewed_by = user.id
    row.reviewed_at = datetime.now(timezone.utc)

    created_task_id = None
    if payload.action == "validate":
        case_id = payload.target_case_id or (row.entity_ids[0] if row.entity_ids else None)
        if case_id is not None:
            task = CaseTask(
                case_entity_id=case_id,
                title=f"Investigate Discover AI pattern: {row.title[:190]}",
                rationale=row.description,
                status="proposed",
                source="discover_ai",
                created_by=user.id,
            )
            db.add(task)
            db.flush()
            created_task_id = task.id

    write_audit(
        db,
        user,
        "pattern_reviewed",
        "pattern",
        str(row.id),
        {"action": payload.action, "status": row.status, "created_task_id": created_task_id},
    )
    db.commit()
    db.refresh(row)
    bus.publish("pattern_reviewed", {"pattern_id": row.id, "status": row.status})
    return {**_serialize_pattern(row), "created_task_id": created_task_id}
