"""Case-centric exploration and single-case isolation (F4)."""

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.audit import audited
from app.database import get_db
from app.graph import build_graph, can_see_entity, entity_scope, relationship_scope, to_cytoscape
from app.models import Agency, CaseFile, Entity, Relationship, User

router = APIRouter(prefix="/api/cases", tags=["cases"])


@router.get("")
def list_cases(
    user: User = Depends(audited("list_cases", "case")),
    db: Session = Depends(get_db),
) -> list[dict]:
    """List all visible crime_event / incident cases with linked counts."""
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
    file_counts = dict(
        db.execute(
            select(CaseFile.case_entity_id, func.count())
            .where(CaseFile.case_entity_id.in_(case_ids))
            .group_by(CaseFile.case_entity_id)
        ).all()
    )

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
            "created_at": e.created_at.isoformat(),
        }
        for e, code in rows
    ]


@router.get("/{case_id}")
def get_case_detail(
    case_id: int,
    user: User = Depends(audited("read_case", "case")),
    db: Session = Depends(get_db),
) -> dict:
    """Single-case isolation: returns case metadata, isolated subgraph, and attached files."""
    if not can_see_entity(db, user, case_id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"no case with id {case_id}")

    row = db.execute(
        select(Entity, Agency.code)
        .join(Agency, Agency.id == Entity.agency_id)
        .where(Entity.id == case_id, Entity.is_deleted.is_(False))
    ).one_or_none()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"no case with id {case_id}")

    case_entity, agency_code = row
    graph = build_graph(db, user, center_id=case_id, depth=2)
    elements = to_cytoscape(graph)

    file_stmt = select(CaseFile).where(CaseFile.case_entity_id == case_id).order_by(CaseFile.created_at.desc())
    if user.role != "admin":
        file_stmt = file_stmt.where(CaseFile.agency_id == user.agency_id)
    files = db.scalars(file_stmt).all()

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
    }
