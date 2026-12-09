"""Case-centric exploration, intake-to-closure Case Board, tasks, notes, and dossiers (F4)."""

import hashlib
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app import detective
from app.audit import audited, compute_hash, write_audit
from app.blockchain import verify_anchor_detailed
from app.database import get_db
from app.events import bus
from app.graph import build_graph, can_see_entity, entity_scope, relationship_scope, to_cytoscape
from app.models import (
    CASE_PRIORITIES,
    CASE_STAGES,
    NOTE_TYPES,
    TASK_STATUSES,
    Agency,
    AuditLog,
    CaseFile,
    CaseNote,
    CaseTask,
    CaseWorkflow,
    Entity,
    Relationship,
    User,
)
from app.routers.map import CITY_CENTROIDS

router = APIRouter(prefix="/api/cases", tags=["cases"])


class CaseCreateRequest(BaseModel):
    title: str = Field(min_length=2, max_length=200)
    crime_type: str = Field(default="incident", max_length=60)
    source_ref: str | None = Field(default=None, max_length=100)
    city: str | None = Field(default=None, max_length=80)
    latitude: float | None = None
    longitude: float | None = None
    priority: str = "medium"
    summary: str = ""
    is_shared: bool = False


class CaseStageUpdateRequest(BaseModel):
    stage: str | None = None
    priority: str | None = None
    assigned_to: int | None = None
    summary: str | None = None
    closure_notes: str | None = None
    force_close: bool = False


class CaseTaskCreateRequest(BaseModel):
    title: str = Field(min_length=2, max_length=240)
    rationale: str = ""
    status: str = "open"
    source: str = "human"


class CaseTaskUpdateRequest(BaseModel):
    status: str


class CaseNoteCreateRequest(BaseModel):
    content: str = Field(min_length=1, max_length=4000)
    note_type: str = "field_note"


class DetectiveChatRequest(BaseModel):
    question: str = Field(min_length=1, max_length=500)
    history: list[dict[str, str]] = Field(default_factory=list)


def _ensure_workflow(db: Session, case_entity_id: int) -> CaseWorkflow:
    wf = db.scalar(select(CaseWorkflow).where(CaseWorkflow.case_entity_id == case_entity_id))
    if wf is None:
        wf = CaseWorkflow(case_entity_id=case_entity_id, stage="intake", priority="medium", summary="")
        db.add(wf)
        db.flush()
    return wf


def _workflow_out(wf: CaseWorkflow, users_by_id: dict[int, str]) -> dict:
    return {
        "stage": wf.stage,
        "priority": wf.priority,
        "assigned_to": wf.assigned_to,
        "assigned_username": users_by_id.get(wf.assigned_to) if wf.assigned_to else None,
        "summary": wf.summary,
        "closure_notes": wf.closure_notes,
        "approved_by": wf.approved_by,
        "approved_username": users_by_id.get(wf.approved_by) if wf.approved_by else None,
        "closed_at": wf.closed_at.isoformat() if wf.closed_at else None,
        "updated_at": wf.updated_at.isoformat() if wf.updated_at else None,
    }


def _task_out(task: CaseTask, users_by_id: dict[int, str]) -> dict:
    return {
        "id": task.id,
        "case_entity_id": task.case_entity_id,
        "title": task.title,
        "rationale": task.rationale,
        "status": task.status,
        "source": task.source,
        "approved_by": task.approved_by,
        "approved_username": users_by_id.get(task.approved_by) if task.approved_by else None,
        "created_at": task.created_at.isoformat(),
    }


def _note_out(note: CaseNote, users_by_id: dict[int, str]) -> dict:
    return {
        "id": note.id,
        "case_entity_id": note.case_entity_id,
        "author_id": note.author_id,
        "author_username": users_by_id.get(note.author_id) if note.author_id else "system",
        "note_type": note.note_type,
        "content": note.content,
        "created_at": note.created_at.isoformat(),
    }


@router.get("")
def list_cases(
    user: User = Depends(audited("list_cases", "case")),
    db: Session = Depends(get_db),
) -> list[dict]:
    """List all visible cases with workflow stages, task counts, and linked counts."""
    stmt = (
        select(Entity, Agency.code)
        .join(Agency, Agency.id == Entity.agency_id)
        .where(Entity.entity_type == "crime_event", Entity.is_deleted.is_(False))
        .order_by(Entity.created_at.desc())
    )
    scope = entity_scope(user)
    if scope is not None:
        stmt = stmt.where(scope)

    rows = db.execute(stmt).all()
    if not rows:
        return []

    case_ids = [e.id for e, _ in rows]
    users_by_id = dict(db.execute(select(User.id, User.username)).all())

    workflows = {
        wf.case_entity_id: wf
        for wf in db.scalars(select(CaseWorkflow).where(CaseWorkflow.case_entity_id.in_(case_ids))).all()
    }
    created_wf = False
    for cid in case_ids:
        if cid not in workflows:
            workflows[cid] = _ensure_workflow(db, cid)
            created_wf = True
    if created_wf:
        db.commit()

    file_counts = dict(
        db.execute(
            select(CaseFile.case_entity_id, func.count())
            .where(CaseFile.case_entity_id.in_(case_ids))
            .group_by(CaseFile.case_entity_id)
        ).all()
    )

    task_rows = db.execute(
        select(CaseTask.case_entity_id, CaseTask.status, func.count())
        .where(CaseTask.case_entity_id.in_(case_ids))
        .group_by(CaseTask.case_entity_id, CaseTask.status)
    ).all()
    open_tasks: dict[int, int] = {cid: 0 for cid in case_ids}
    proposed_tasks: dict[int, int] = {cid: 0 for cid in case_ids}
    for cid, st, cnt in task_rows:
        if st == "open":
            open_tasks[cid] += cnt
        elif st == "proposed":
            proposed_tasks[cid] += cnt

    rel_stmt = select(Relationship).where(
        or_(
            Relationship.src_entity_id.in_(case_ids),
            Relationship.dst_entity_id.in_(case_ids),
        )
    )
    r_scope = relationship_scope(user)
    if r_scope is not None:
        rel_stmt = rel_stmt.where(r_scope)
    rels = db.scalars(rel_stmt).all()

    link_counts: dict[int, int] = {cid: 0 for cid in case_ids}
    for r in rels:
        if r.src_entity_id in link_counts:
            link_counts[r.src_entity_id] += 1
        if r.dst_entity_id in link_counts:
            link_counts[r.dst_entity_id] += 1

    return [
        {
            "id": e.id,
            "name": e.name,
            "source_ref": e.source_ref,
            "agency_code": code,
            "is_shared": e.is_shared,
            "latitude": e.latitude,
            "longitude": e.longitude,
            "attributes": e.attributes or {},
            "file_count": file_counts.get(e.id, 0),
            "linked_count": link_counts.get(e.id, 0),
            "open_task_count": open_tasks.get(e.id, 0),
            "proposed_task_count": proposed_tasks.get(e.id, 0),
            "workflow": _workflow_out(workflows[e.id], users_by_id),
            "created_at": e.created_at.isoformat(),
        }
        for e, code in rows
    ]


@router.post("", status_code=status.HTTP_201_CREATED)
def create_case(
    payload: CaseCreateRequest,
    user: User = Depends(audited("case_intake", "case")),
    db: Session = Depends(get_db),
) -> dict:
    """Human Case Intake: opens a new case in `intake` stage."""
    if payload.priority not in CASE_PRIORITIES:
        raise HTTPException(status_code=422, detail=f"priority must be one of {CASE_PRIORITIES}")

    lat, lng = payload.latitude, payload.longitude
    city = (payload.city or "").strip()
    if (lat is None or lng is None) and city.lower() in CITY_CENTROIDS:
        lat, lng = CITY_CENTROIDS[city.lower()]

    case_ent = Entity(
        entity_type="crime_event",
        name=payload.title.strip(),
        attributes={
            "crime_type": payload.crime_type.strip() or "incident",
            "status": "intake",
            **({"city": city} if city else {}),
        },
        agency_id=user.agency_id,
        source_ref=payload.source_ref.strip() if payload.source_ref else None,
        is_shared=payload.is_shared,
        latitude=lat,
        longitude=lng,
    )
    db.add(case_ent)
    db.flush()

    wf = CaseWorkflow(
        case_entity_id=case_ent.id,
        stage="intake",
        priority=payload.priority,
        assigned_to=user.id,
        summary=payload.summary.strip(),
    )
    db.add(wf)
    write_audit(
        db,
        user,
        "case_created",
        "case",
        str(case_ent.id),
        {"title": case_ent.name, "priority": payload.priority, "is_shared": payload.is_shared},
    )
    db.commit()
    db.refresh(case_ent)
    db.refresh(wf)
    bus.publish("case_created", {"case_id": case_ent.id})
    users_by_id = {user.id: user.username}
    agency = db.get(Agency, user.agency_id)
    return {
        "id": case_ent.id,
        "name": case_ent.name,
        "source_ref": case_ent.source_ref,
        "agency_code": agency.code if agency else "?",
        "is_shared": case_ent.is_shared,
        "latitude": case_ent.latitude,
        "longitude": case_ent.longitude,
        "attributes": case_ent.attributes or {},
        "file_count": 0,
        "linked_count": 0,
        "open_task_count": 0,
        "proposed_task_count": 0,
        "workflow": _workflow_out(wf, users_by_id),
        "created_at": case_ent.created_at.isoformat(),
    }


def _load_visible_case(db: Session, user: User, case_id: int) -> tuple[Entity, str]:
    if not can_see_entity(db, user, case_id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"no case with id {case_id}")
    row = db.execute(
        select(Entity, Agency.code)
        .join(Agency, Agency.id == Entity.agency_id)
        .where(
            Entity.id == case_id,
            Entity.entity_type == "crime_event",
            Entity.is_deleted.is_(False),
        )
    ).one_or_none()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"no case with id {case_id}")
    return row


@router.get("/{case_id}")
def get_case_detail(
    case_id: int,
    user: User = Depends(audited("read_case", "case")),
    db: Session = Depends(get_db),
) -> dict:
    """Single-case isolation: metadata, workflow state, subgraph, files, tasks, and notes."""
    case_entity, agency_code = _load_visible_case(db, user, case_id)
    wf = _ensure_workflow(db, case_id)
    db.commit()

    users_by_id = dict(db.execute(select(User.id, User.username)).all())
    graph = build_graph(db, user, center_id=case_id, depth=2)
    elements = to_cytoscape(graph)

    file_stmt = select(CaseFile).where(CaseFile.case_entity_id == case_id).order_by(CaseFile.created_at.desc())
    if user.role != "admin":
        file_stmt = file_stmt.where(CaseFile.agency_id == user.agency_id)
    files = db.scalars(file_stmt).all()

    tasks = db.scalars(
        select(CaseTask).where(CaseTask.case_entity_id == case_id).order_by(CaseTask.created_at.desc())
    ).all()
    notes = db.scalars(
        select(CaseNote).where(CaseNote.case_entity_id == case_id).order_by(CaseNote.created_at.desc())
    ).all()

    assignees = [
        {"id": u.id, "username": u.username, "role": u.role}
        for u in db.scalars(select(User).order_by(User.username)).all()
    ]

    return {
        "case": {
            "id": case_entity.id,
            "name": case_entity.name,
            "entity_type": case_entity.entity_type,
            "source_ref": case_entity.source_ref,
            "agency_code": agency_code,
            "is_shared": case_entity.is_shared,
            "latitude": case_entity.latitude,
            "longitude": case_entity.longitude,
            "attributes": case_entity.attributes or {},
            "created_at": case_entity.created_at.isoformat(),
        },
        "workflow": _workflow_out(wf, users_by_id),
        "graph": elements,
        "files": [
            {
                "id": f.id,
                "filename": f.filename,
                "file_type": f.file_type,
                "metadata": f.metadata_json or {},
                "created_at": f.created_at.isoformat(),
            }
            for f in files
        ],
        "tasks": [_task_out(t, users_by_id) for t in tasks],
        "notes": [_note_out(n, users_by_id) for n in notes],
        "assignees": assignees,
    }


@router.patch("/{case_id}/stage")
def update_case_stage(
    case_id: int,
    payload: CaseStageUpdateRequest,
    user: User = Depends(audited("case_workflow_update", "case")),
    db: Session = Depends(get_db),
) -> dict:
    """Update workflow stage/assignment with mandatory human/supervisor gate on closure."""
    case_entity, _ = _load_visible_case(db, user, case_id)
    if user.role != "admin" and case_entity.agency_id != user.agency_id:
        raise HTTPException(status_code=403, detail="cannot modify another agency's case workflow")

    wf = _ensure_workflow(db, case_id)
    if payload.priority is not None:
        if payload.priority not in CASE_PRIORITIES:
            raise HTTPException(status_code=422, detail=f"priority must be one of {CASE_PRIORITIES}")
        wf.priority = payload.priority
    if payload.assigned_to is not None:
        if db.get(User, payload.assigned_to) is None:
            raise HTTPException(status_code=404, detail=f"no user with id {payload.assigned_to}")
        wf.assigned_to = payload.assigned_to
    if payload.summary is not None:
        wf.summary = payload.summary.strip()
    if payload.closure_notes is not None:
        wf.closure_notes = payload.closure_notes.strip()

    prev_stage = wf.stage
    if payload.stage is not None:
        if payload.stage not in CASE_STAGES:
            raise HTTPException(status_code=422, detail=f"stage must be one of {CASE_STAGES}")
        if payload.stage == "closed":
            if user.role != "admin":
                raise HTTPException(
                    status_code=403,
                    detail="Sovereignty gate: supervisor/admin sign-off is required to close a case.",
                )
            open_count = db.scalar(
                select(func.count())
                .select_from(CaseTask)
                .where(CaseTask.case_entity_id == case_id, CaseTask.status == "open")
            )
            if open_count and not payload.force_close:
                raise HTTPException(
                    status_code=409,
                    detail=f"{open_count} open task(s) remain. Complete them or confirm supervisor override.",
                )
            wf.approved_by = user.id
            wf.closed_at = datetime.now(timezone.utc)
        elif prev_stage == "closed":
            wf.closed_at = None
            wf.approved_by = None
        wf.stage = payload.stage
        attrs = dict(case_entity.attributes or {})
        attrs["status"] = payload.stage
        case_entity.attributes = attrs

    action = "case_closed" if wf.stage == "closed" and prev_stage != "closed" else "case_stage_changed"
    write_audit(
        db,
        user,
        action,
        "case",
        str(case_id),
        {"from_stage": prev_stage, "to_stage": wf.stage, "priority": wf.priority},
    )
    db.commit()
    db.refresh(wf)
    bus.publish("case_updated", {"case_id": case_id, "stage": wf.stage})
    users_by_id = dict(db.execute(select(User.id, User.username)).all())
    return _workflow_out(wf, users_by_id)


@router.post("/{case_id}/tasks", status_code=status.HTTP_201_CREATED)
def create_case_task(
    case_id: int,
    payload: CaseTaskCreateRequest,
    user: User = Depends(audited("case_task_create", "case")),
    db: Session = Depends(get_db),
) -> dict:
    _load_visible_case(db, user, case_id)
    if payload.status not in TASK_STATUSES:
        raise HTTPException(status_code=422, detail=f"status must be one of {TASK_STATUSES}")
    task = CaseTask(
        case_entity_id=case_id,
        title=payload.title.strip(),
        rationale=payload.rationale.strip(),
        status=payload.status,
        source=payload.source,
        approved_by=user.id if payload.status == "open" else None,
        created_by=user.id,
    )
    db.add(task)
    db.flush()
    write_audit(
        db,
        user,
        "case_task_created",
        "case_task",
        str(task.id),
        {"case_id": case_id, "status": task.status, "source": task.source},
    )
    db.commit()
    db.refresh(task)
    bus.publish("case_updated", {"case_id": case_id})
    users_by_id = dict(db.execute(select(User.id, User.username)).all())
    return _task_out(task, users_by_id)


@router.patch("/{case_id}/tasks/{task_id}")
def update_case_task(
    case_id: int,
    task_id: int,
    payload: CaseTaskUpdateRequest,
    user: User = Depends(audited("case_task_update", "case")),
    db: Session = Depends(get_db),
) -> dict:
    """Human gate to Accept (`proposed -> open`), Complete (`open -> completed`), or Dismiss a lead/task."""
    _load_visible_case(db, user, case_id)
    task = db.get(CaseTask, task_id)
    if task is None or task.case_entity_id != case_id:
        raise HTTPException(status_code=404, detail=f"no task {task_id} for case {case_id}")
    if payload.status not in TASK_STATUSES:
        raise HTTPException(status_code=422, detail=f"status must be one of {TASK_STATUSES}")

    prev = task.status
    task.status = payload.status
    if payload.status in ("open", "completed") and task.approved_by is None:
        task.approved_by = user.id

    action = "lead_approved" if prev == "proposed" and payload.status == "open" else "case_task_updated"
    write_audit(
        db,
        user,
        action,
        "case_task",
        str(task.id),
        {"case_id": case_id, "from_status": prev, "to_status": payload.status, "source": task.source},
    )
    db.commit()
    db.refresh(task)
    bus.publish("case_updated", {"case_id": case_id})
    users_by_id = dict(db.execute(select(User.id, User.username)).all())
    return _task_out(task, users_by_id)


@router.post("/{case_id}/notes", status_code=status.HTTP_201_CREATED)
def create_case_note(
    case_id: int,
    payload: CaseNoteCreateRequest,
    user: User = Depends(audited("case_note_create", "case")),
    db: Session = Depends(get_db),
) -> dict:
    _load_visible_case(db, user, case_id)
    if payload.note_type not in NOTE_TYPES:
        raise HTTPException(status_code=422, detail=f"note_type must be one of {NOTE_TYPES}")
    note = CaseNote(
        case_entity_id=case_id,
        author_id=user.id,
        note_type=payload.note_type,
        content=payload.content.strip(),
    )
    db.add(note)
    db.flush()
    write_audit(db, user, "case_note_added", "case_note", str(note.id), {"case_id": case_id})
    db.commit()
    db.refresh(note)
    bus.publish("case_updated", {"case_id": case_id})
    users_by_id = dict(db.execute(select(User.id, User.username)).all())
    return _note_out(note, users_by_id)


@router.get("/{case_id}/dossier")
def get_case_dossier(
    case_id: int,
    user: User = Depends(audited("case_dossier_export", "case")),
    db: Session = Depends(get_db),
) -> dict:
    """Exportable case dossier summarizing scoped entities, edges, hashed files, tasks, and notes."""
    detail = get_case_detail(case_id, user, db)
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "generated_for": user.username,
        **detail,
    }


@router.get("/{case_id}/files/{file_id}/verify")
def verify_case_file(
    case_id: int,
    file_id: int,
    user: User = Depends(audited("evidence_verify", "case_file")),
    db: Session = Depends(get_db),
) -> dict:
    """Evidence integrity check for one attached file.

    Three independent comparisons, each reported separately:
      1. stored text vs the text hash recorded when the file was approved
         (detects an edit to the evidence content in the database);
      2. registered upload hash vs the hash written into the hash-chained
         `ingest_committed` audit row (detects an edit to the file's metadata);
      3. that audit row itself recomputes to its stored chain hash, plus its
         Merkle/EVM anchor status.
    """
    _load_visible_case(db, user, case_id)
    cf = db.get(CaseFile, file_id)
    if cf is None or cf.case_entity_id != case_id or (user.role != "admin" and cf.agency_id != user.agency_id):
        raise HTTPException(status_code=404, detail=f"no file {file_id} for case {case_id}")

    meta = cf.metadata_json or {}
    registered = meta.get("file_hash")
    recorded_text_hash = meta.get("text_sha256")
    current_text_hash = hashlib.sha256((cf.raw_text or "").encode("utf-8")).hexdigest()

    stmt = select(AuditLog).where(AuditLog.action == "ingest_committed")
    if meta.get("ingest_job_id") is not None:
        stmt = stmt.where(AuditLog.resource_id == str(meta["ingest_job_id"]))
    else:
        stmt = stmt.where(AuditLog.details["filename"].astext == cf.filename)
    audit_rows = db.scalars(stmt.order_by(AuditLog.seq.desc())).all()
    row = audit_rows[0] if audit_rows else None

    checks: dict[str, dict] = {}
    checks["content_vs_recorded_text_hash"] = (
        {"status": "not_recorded", "detail": "file approved before text hashing existed"}
        if not recorded_text_hash
        else {"status": "match" if recorded_text_hash == current_text_hash else "MISMATCH",
              "recorded": recorded_text_hash, "current": current_text_hash}
    )
    if row is None:
        checks["registered_hash_vs_audit_chain"] = {"status": "no_audit_record"}
        checks["audit_record_integrity"] = {"status": "no_audit_record"}
    else:
        chained_hash = (row.details or {}).get("file_hash")
        checks["registered_hash_vs_audit_chain"] = {
            "status": "match" if chained_hash == registered else "MISMATCH",
            "registered": registered, "audit_chain": chained_hash, "audit_seq": row.seq,
        }
        if recorded_text_hash and (row.details or {}).get("text_sha256") not in (None, recorded_text_hash):
            checks["content_vs_recorded_text_hash"]["status"] = "MISMATCH"
            checks["content_vs_recorded_text_hash"]["audit_chain"] = row.details.get("text_sha256")
        recomputed = compute_hash(
            row.seq, row.user_id, row.action, row.resource_type, row.resource_id,
            row.timestamp, row.details, row.prev_hash,
        )
        _, anchor_state = verify_anchor_detailed(
            row.hash, row.seq, row.action, row.tx_hash, row.merkle_root, row.merkle_proof, row.chain_network
        )
        checks["audit_record_integrity"] = {
            "status": "match" if recomputed == row.hash else "MISMATCH",
            "audit_seq": row.seq, "anchor_status": anchor_state, "tx_hash": row.tx_hash,
            "chain_network": row.chain_network,
        }

    statuses = [c["status"] for c in checks.values()]
    verdict = "tampered" if "MISMATCH" in statuses else (
        "verified" if all(s == "match" for s in statuses) else "partially_verifiable")
    return {"case_id": case_id, "file_id": file_id, "filename": cf.filename,
            "verdict": verdict, "registered_sha256": registered, "checks": checks}


@router.post("/{case_id}/detective/reconstruct")
def detective_reconstruct(
    case_id: int,
    user: User = Depends(audited("detective_reconstruct", "case")),
    db: Session = Depends(get_db),
) -> dict:
    """Detective AI: reconstruct cited chronological case narrative from scoped records."""
    _load_visible_case(db, user, case_id)
    return detective.reconstruct_narrative(db, user, case_id)


@router.post("/{case_id}/detective/analyze")
def detective_analyze(
    case_id: int,
    user: User = Depends(audited("detective_analyze", "case")),
    db: Session = Depends(get_db),
) -> dict:
    """Detective AI: identify evidence gaps & write proposed next steps awaiting human approval."""
    _load_visible_case(db, user, case_id)
    res = detective.analyze_gaps_and_leads(db, user, case_id)
    db.commit()
    if res["proposed_leads"]:
        bus.publish("case_updated", {"case_id": case_id})
    return res


@router.post("/{case_id}/detective/chat")
def detective_chat(
    case_id: int,
    payload: DetectiveChatRequest,
    user: User = Depends(audited("detective_chat", "case")),
    db: Session = Depends(get_db),
) -> dict:
    """Detective AI: multi-turn case-scoped Q&A with entity and file citations."""
    _load_visible_case(db, user, case_id)
    return detective.chat_with_case(db, user, case_id, payload.question, payload.history)
