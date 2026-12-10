"""Entity search, detail and creation - F4.

Real as of W3. Every query is scoped through the predicates in graph.py, so a
search result and a graph node agree about what this user is allowed to see.
"""

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.audit import audited, write_audit
from app.database import get_db
from app.events import bus
from app.graph import can_see_entity, entity_scope, relationship_scope
from app.models import Agency, Entity, Relationship, User
from app.schemas import (
    EntityCreate,
    EntityDetailOut,
    EntityOut,
    EntitySearchResult,
    EntityUpdate,
    RelationshipCreate,
    RelationshipOut,
    RelationshipUpdate,
)

router = APIRouter(prefix="/api/entities", tags=["entities"])


def _search_result(entity: Entity, agency_code: str) -> EntitySearchResult:
    return EntitySearchResult(
        id=entity.id,
        entity_type=entity.entity_type,
        name=entity.name,
        agency_code=agency_code,
        is_shared=entity.is_shared,
    )


def _entity_out(entity: Entity, agency_code: str) -> EntityOut:
    return EntityOut(
        id=entity.id,
        entity_type=entity.entity_type,
        name=entity.name,
        attributes=entity.attributes or {},
        agency_id=entity.agency_id,
        agency_code=agency_code,
        source_ref=entity.source_ref,
        is_shared=entity.is_shared,
        latitude=entity.latitude,
        longitude=entity.longitude,
        created_at=entity.created_at,
    )


@router.get("", response_model=list[EntitySearchResult])
def search_entities(
    type: str | None = Query(default=None, description="filter by entity_type"),
    q: str | None = Query(default=None, description="case-insensitive partial name match"),
    limit: int = Query(default=50, ge=1, le=500),
    user: User = Depends(audited("search", "entity")),
    db: Session = Depends(get_db),
) -> list[EntitySearchResult]:
    """Agency-scoped search. F4: case-insensitive partial match on name."""
    stmt = (
        select(Entity, Agency.code)
        .join(Agency, Agency.id == Entity.agency_id)
        .where(Entity.is_deleted.is_(False))
    )
    scope = entity_scope(user)
    if scope is not None:
        stmt = stmt.where(scope)
    if type:
        stmt = stmt.where(Entity.entity_type == type)
    if q:
        # ilike with escaped wildcards - a search for "100%" should look for
        # that text, not match everything.
        needle = q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        stmt = stmt.where(Entity.name.ilike(f"%{needle}%", escape="\\"))
    stmt = stmt.order_by(Entity.name).limit(limit)
    return [_search_result(e, code) for e, code in db.execute(stmt).all()]


@router.get("/{entity_id}", response_model=EntityDetailOut)
def get_entity(
    entity_id: int,
    user: User = Depends(audited("read", "entity")),
    db: Session = Depends(get_db),
) -> EntityDetailOut:
    """The record, its visible relationships, and the neighbours they reach.

    404 rather than 403 for an entity in another agency, so the response does
    not confirm that a record the caller has no claim on exists.
    """
    if not can_see_entity(db, user, entity_id):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"no entity with id {entity_id}",
        )

    entity, agency_code = db.execute(
        select(Entity, Agency.code)
        .join(Agency, Agency.id == Entity.agency_id)
        .where(Entity.id == entity_id)
    ).one()

    rel_stmt = select(Relationship).where(
        or_(
            Relationship.src_entity_id == entity_id,
            Relationship.dst_entity_id == entity_id,
        )
    )
    rel_scope = relationship_scope(user)
    if rel_scope is not None:
        rel_stmt = rel_stmt.where(rel_scope)
    relationships = db.scalars(rel_stmt).all()

    # Only edges whose far end is also visible - otherwise the panel would name
    # an entity the caller is not allowed to know about.
    other_ids = {
        r.dst_entity_id if r.src_entity_id == entity_id else r.src_entity_id
        for r in relationships
    }
    neighbour_stmt = select(Entity, Agency.code).join(
        Agency, Agency.id == Entity.agency_id
    ).where(Entity.id.in_(other_ids or {0}))
    ent_scope = entity_scope(user)
    if ent_scope is not None:
        neighbour_stmt = neighbour_stmt.where(ent_scope)
    neighbours = {e.id: (e, code) for e, code in db.execute(neighbour_stmt).all()}

    names = {entity_id: entity.name} | {i: e.name for i, (e, _) in neighbours.items()}
    agency_codes = dict(db.execute(select(Agency.id, Agency.code)).all())

    visible_rels = [
        r
        for r in relationships
        if (r.dst_entity_id if r.src_entity_id == entity_id else r.src_entity_id)
        in neighbours
    ]

    return EntityDetailOut(
        entity=_entity_out(entity, agency_code),
        relationships=[
            RelationshipOut(
                id=r.id,
                src_entity_id=r.src_entity_id,
                src_name=names[r.src_entity_id],
                dst_entity_id=r.dst_entity_id,
                dst_name=names[r.dst_entity_id],
                rel_type=r.rel_type,
                confidence=r.confidence,
                valid_from=r.valid_from,
                valid_to=r.valid_to,
                source_case=r.source_case,
                agency_code=agency_codes[r.agency_id],
            )
            for r in visible_rels
        ],
        neighbours=[
            _search_result(e, code) for e, code in sorted(
                neighbours.values(), key=lambda pair: pair[0].name
            )
        ],
    )


@router.post("", response_model=EntityOut, status_code=status.HTTP_201_CREATED)
def create_entity(
    payload: EntityCreate,
    user: User = Depends(audited("create", "entity", admin=True)),
    db: Session = Depends(get_db),
) -> EntityOut:
    """Admin only. The agency is stamped from the caller's token, never taken
    from the body, so a caller cannot file a record against another agency."""
    agency = db.get(Agency, user.agency_id)
    if agency is None:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"user {user.id} references agency {user.agency_id}, which does not exist",
        )
    entity = Entity(
        entity_type=payload.entity_type.value,
        name=payload.name,
        attributes=payload.attributes,
        agency_id=user.agency_id,
        source_ref=payload.source_ref,
        is_shared=payload.is_shared,
        latitude=payload.latitude,
        longitude=payload.longitude,
    )
    db.add(entity)
    db.commit()
    db.refresh(entity)
    bus.publish("entity_created", {"entity_id": entity.id, "entity_type": entity.entity_type})
    return _entity_out(entity, agency.code)


@router.patch("/{entity_id}", response_model=EntityOut)
def update_entity(
    entity_id: int,
    payload: EntityUpdate,
    user: User = Depends(audited("update", "entity")),
    db: Session = Depends(get_db),
) -> EntityOut:
    """Update an entity's fields or coordinates dynamically."""
    if not can_see_entity(db, user, entity_id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"no entity with id {entity_id}")
    entity = db.get(Entity, entity_id)
    if entity is None or entity.is_deleted:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"no entity with id {entity_id}")
    if user.role != "admin" and entity.agency_id != user.agency_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="cannot modify another agency's entity")

    for field in ("name", "attributes", "source_ref", "is_shared", "latitude", "longitude"):
        val = getattr(payload, field)
        if val is not None:
            setattr(entity, field, val)
    db.commit()
    db.refresh(entity)
    agency = db.get(Agency, entity.agency_id)
    bus.publish("entity_updated", {"entity_id": entity.id})
    return _entity_out(entity, agency.code if agency else "?")


@router.delete("/{entity_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_entity(
    entity_id: int,
    user: User = Depends(audited("delete", "entity", admin=True)),
    db: Session = Depends(get_db),
) -> None:
    """Soft-delete an entity (preserves audit trail integrity)."""
    entity = db.get(Entity, entity_id)
    if entity is None or entity.is_deleted:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"no entity with id {entity_id}")
    entity.is_deleted = True
    db.commit()
    bus.publish("entity_deleted", {"entity_id": entity_id})


@router.post("/relationships", response_model=RelationshipOut, status_code=status.HTTP_201_CREATED)
def create_relationship(
    payload: RelationshipCreate,
    user: User = Depends(audited("create", "relationship")),
    db: Session = Depends(get_db),
) -> RelationshipOut:
    """Create a dated relationship between two visible entities."""
    for eid in (payload.src_entity_id, payload.dst_entity_id):
        if not can_see_entity(db, user, eid):
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"no entity with id {eid}")
    rel = Relationship(
        src_entity_id=payload.src_entity_id,
        dst_entity_id=payload.dst_entity_id,
        rel_type=payload.rel_type,
        confidence=payload.confidence,
        weight=payload.weight,
        valid_from=payload.valid_from,
        valid_to=payload.valid_to,
        source_case=payload.source_case,
        agency_id=user.agency_id,
    )
    db.add(rel)
    db.commit()
    db.refresh(rel)
    src = db.get(Entity, rel.src_entity_id)
    dst = db.get(Entity, rel.dst_entity_id)
    agency = db.get(Agency, rel.agency_id)
    bus.publish("relationship_created", {"relationship_id": rel.id})
    return RelationshipOut(
        id=rel.id,
        src_entity_id=rel.src_entity_id,
        src_name=src.name if src else str(rel.src_entity_id),
        dst_entity_id=rel.dst_entity_id,
        dst_name=dst.name if dst else str(rel.dst_entity_id),
        rel_type=rel.rel_type,
        confidence=rel.confidence,
        valid_from=rel.valid_from,
        valid_to=rel.valid_to,
        source_case=rel.source_case,
        agency_code=agency.code if agency else "?",
    )


def _rel_snapshot(rel: Relationship) -> dict:
    return {
        "src_entity_id": rel.src_entity_id,
        "dst_entity_id": rel.dst_entity_id,
        "rel_type": rel.rel_type,
        "confidence": rel.confidence,
        "valid_from": rel.valid_from.isoformat() if rel.valid_from else None,
        "valid_to": rel.valid_to.isoformat() if rel.valid_to else None,
        "source_case": rel.source_case,
    }


@router.patch("/relationships/{relationship_id}", response_model=RelationshipOut)
def update_relationship(
    relationship_id: int,
    payload: RelationshipUpdate,
    user: User = Depends(audited("update", "relationship")),
    db: Session = Depends(get_db),
) -> RelationshipOut:
    """Revise a link when evidence changes: refute a suspicion (confidence 0,
    closed window), re-date an ownership, correct a type.

    Nothing is deleted. The previous values and the reason go into the
    hash-chained audit log, so the investigation keeps the history of what was
    believed and when it changed.
    """
    rel = db.get(Relationship, relationship_id)
    # Same 404 for "missing" and "another agency's edge" - see get_entity.
    if rel is None or (user.role != "admin" and rel.agency_id != user.agency_id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"no relationship with id {relationship_id}")
    before = _rel_snapshot(rel)
    for field in ("rel_type", "confidence", "valid_from", "valid_to"):
        val = getattr(payload, field)
        if val is not None:
            setattr(rel, field, val)
    if rel.valid_to is not None and rel.valid_to < rel.valid_from:
        raise HTTPException(status_code=422, detail="valid_to cannot be earlier than valid_from")
    write_audit(
        db, user, "relationship_revised", "relationship", str(rel.id),
        {"before": before, "after": _rel_snapshot(rel), "reason": payload.reason},
    )
    db.commit()
    db.refresh(rel)
    src = db.get(Entity, rel.src_entity_id)
    dst = db.get(Entity, rel.dst_entity_id)
    agency = db.get(Agency, rel.agency_id)
    bus.publish("relationship_updated", {"relationship_id": rel.id})
    return RelationshipOut(
        id=rel.id,
        src_entity_id=rel.src_entity_id,
        src_name=src.name if src else str(rel.src_entity_id),
        dst_entity_id=rel.dst_entity_id,
        dst_name=dst.name if dst else str(rel.dst_entity_id),
        rel_type=rel.rel_type,
        confidence=rel.confidence,
        valid_from=rel.valid_from,
        valid_to=rel.valid_to,
        source_case=rel.source_case,
        agency_code=agency.code if agency else "?",
    )
