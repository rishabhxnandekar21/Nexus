"""Pattern recognition routes (F7)."""

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit import audited
from app.database import get_db
from app.models import DetectedPattern, User
from app.patterns import detect_and_store_patterns

router = APIRouter(prefix="/api/patterns", tags=["patterns"])


@router.post("/run")
def run_pattern_detection(
    user: User = Depends(audited("patterns_run", "pattern")),
    db: Session = Depends(get_db),
) -> list[dict]:
    patterns = detect_and_store_patterns(db, user)
    db.commit()
    return patterns


@router.get("")
def list_patterns(
    user: User = Depends(audited("patterns_list", "pattern")),
    db: Session = Depends(get_db),
) -> list[dict]:
    stmt = select(DetectedPattern).order_by(DetectedPattern.detected_at.desc()).limit(20)
    if user.role != "admin":
        stmt = stmt.where(DetectedPattern.agency_id == user.agency_id)
    rows = db.scalars(stmt).all()
    if not rows:
        # Compute on the fly if none stored yet
        patterns = detect_and_store_patterns(db, user)
        db.commit()
        return patterns
    return [
        {
            "pattern_type": r.pattern_type,
            "title": r.title,
            "description": r.description,
            "confidence": r.confidence,
            "entity_ids": r.entity_ids,
            "centroid_lat": r.centroid_lat,
            "centroid_lng": r.centroid_lng,
        }
        for r in rows
    ]
