"""Universal ingestion routes with mandatory AI authenticity & human approval gate (F1)."""

from datetime import date, datetime, timezone

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit import audited, write_audit
from app.database import get_db
from app.events import bus
from app.graph import can_see_entity
from app.ingest import analyze_authenticity_and_links, classify_and_extract, parse_file
from app.models import CaseFile, Entity, IngestJob, Relationship, User

router = APIRouter(prefix="/api/ingest", tags=["ingest"])


@router.post("/stage", status_code=status.HTTP_201_CREATED)
async def stage_upload(
    file: UploadFile = File(...),
    target_case_id: int | None = Form(default=None),
    user: User = Depends(audited("ingest_stage", "ingest_job")),
    db: Session = Depends(get_db),
) -> dict:
    """Parse any-format file, run AI extraction + authenticity check, and stage for human approval."""
    if target_case_id is not None and not can_see_entity(db, user, target_case_id):
        raise HTTPException(status_code=404, detail=f"no case with id {target_case_id}")

    raw_bytes = await file.read()
    filename = file.filename or "upload.txt"
    fmt, raw_text, rows = parse_file(filename, raw_bytes)
    domain, extracted = classify_and_extract(filename, raw_text, rows)
    auth_score, flags, links_found = analyze_authenticity_and_links(
        db, user, extracted, raw_text, target_case_id
    )

    job = IngestJob(
        filename=filename,
        detected_format=fmt,
        detected_domain=domain,
        status="pending_approval",
        authenticity_score=auth_score,
        flags=flags,
        staged_payload={"raw_text": raw_text[:12000], **extracted},
        links_found=links_found,
        target_case_id=target_case_id,
        agency_id=user.agency_id,
        created_by=user.id,
    )
    db.add(job)
    db.commit()
    db.refresh(job)
    return _job_out(job)


@router.get("/jobs")
def list_jobs(
    status_filter: str = "all",
    user: User = Depends(audited("ingest_list", "ingest_job")),
    db: Session = Depends(get_db),
) -> list[dict]:
    stmt = select(IngestJob).order_by(IngestJob.created_at.desc())
    if user.role != "admin":
        stmt = stmt.where(IngestJob.agency_id == user.agency_id)
    if status_filter in ("pending_approval", "approved", "rejected"):
        stmt = stmt.where(IngestJob.status == status_filter)
    return [_job_out(j) for j in db.scalars(stmt).all()]


@router.post("/{job_id}/approve")
def approve_job(
    job_id: int,
    user: User = Depends(audited("ingest_approve", "ingest_job")),
    db: Session = Depends(get_db),
) -> dict:
    """Human approval gate: commits staged entities, relationships, and case file into PostgreSQL."""
    job = db.get(IngestJob, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail=f"no ingest job with id {job_id}")
    if user.role != "admin" and job.agency_id != user.agency_id:
        raise HTTPException(status_code=403, detail="cannot approve another agency's ingest job")
    if job.status != "pending_approval":
        raise HTTPException(status_code=409, detail=f"job {job_id} is already {job.status}")

    payload = job.staged_payload or {}
    temp_to_real: dict[str, int] = {}
    link_map = {
        lk["extracted_temp_id"]: lk["existing_entity_id"]
        for lk in (job.links_found or [])
        if lk.get("extracted_temp_id") and lk.get("existing_entity_id")
    }

    created_entities = 0
    for item in payload.get("entities") or []:
        tid = item.get("temp_id")
        if tid in link_map:
            temp_to_real[tid] = link_map[tid]
            continue
        etype = item.get("entity_type") or "person"
        if etype not in ("person", "vehicle", "location", "phone", "organization", "crime_event"):
            etype = "person"
        ent = Entity(
            entity_type=etype,
            name=str(item.get("name") or "Unknown")[:200],
            attributes=item.get("attributes") or {},
            agency_id=job.agency_id,
            source_ref=item.get("source_ref") or job.filename[:100],
            is_shared=True,
            latitude=item.get("latitude"),
            longitude=item.get("longitude"),
        )
        db.add(ent)
        db.flush()
        if tid:
            temp_to_real[tid] = ent.id
        created_entities += 1

    created_rels = 0
    for rel in payload.get("relationships") or []:
        src_id = temp_to_real.get(rel.get("src_temp_id"))
        dst_id = temp_to_real.get(rel.get("dst_temp_id"))
        if not src_id or not dst_id or src_id == dst_id:
            continue
        try:
            vf = date.fromisoformat(str(rel.get("valid_from") or date.today().isoformat()))
        except ValueError:
            vf = date.today()
        db.add(
            Relationship(
                src_entity_id=src_id,
                dst_entity_id=dst_id,
                rel_type=str(rel.get("rel_type") or "associated_with")[:30],
                confidence=float(rel.get("confidence") or 0.8),
                valid_from=vf,
                source_case=job.filename[:100],
                agency_id=job.agency_id,
            )
        )
        created_rels += 1

    # Link all extracted entities to target_case_id & save CaseFile if provided
    if job.target_case_id is not None:
        db.add(
            CaseFile(
                case_entity_id=job.target_case_id,
                filename=job.filename,
                file_type=job.detected_format,
                raw_text=str(payload.get("raw_text") or ""),
                metadata_json={"domain": job.detected_domain, "authenticity_score": job.authenticity_score},
                agency_id=job.agency_id,
                uploaded_by=user.id,
            )
        )
        for real_id in set(temp_to_real.values()):
            if real_id != job.target_case_id:
                db.add(
                    Relationship(
                        src_entity_id=real_id,
                        dst_entity_id=job.target_case_id,
                        rel_type="evidence_in",
                        confidence=job.authenticity_score,
                        valid_from=date.today(),
                        source_case=job.filename[:100],
                        agency_id=job.agency_id,
                    )
                )
                created_rels += 1

    job.status = "approved"
    job.reviewed_by = user.id
    job.reviewed_at = datetime.now(timezone.utc)
    write_audit(
        db,
        user,
        "ingest_committed",
        "ingest_job",
        str(job.id),
        {"created_entities": created_entities, "created_rels": created_rels, "filename": job.filename},
    )
    db.commit()
    db.refresh(job)
    bus.publish("ingest_approved", {"job_id": job.id, "created_entities": created_entities})
    return _job_out(job)


@router.post("/{job_id}/reject")
def reject_job(
    job_id: int,
    user: User = Depends(audited("ingest_reject", "ingest_job")),
    db: Session = Depends(get_db),
) -> dict:
    job = db.get(IngestJob, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail=f"no ingest job with id {job_id}")
    if job.status != "pending_approval":
        raise HTTPException(status_code=409, detail=f"job {job_id} is already {job.status}")
    job.status = "rejected"
    job.reviewed_by = user.id
    job.reviewed_at = datetime.now(timezone.utc)
    write_audit(db, user, "ingest_rejected", "ingest_job", str(job.id), {"filename": job.filename})
    db.commit()
    db.refresh(job)
    return _job_out(job)


def _job_out(job: IngestJob) -> dict:
    return {
        "id": job.id,
        "filename": job.filename,
        "detected_format": job.detected_format,
        "detected_domain": job.detected_domain,
        "status": job.status,
        "authenticity_score": job.authenticity_score,
        "flags": job.flags or [],
        "staged_payload": job.staged_payload or {},
        "links_found": job.links_found or [],
        "target_case_id": job.target_case_id,
        "created_at": job.created_at.isoformat(),
    }
