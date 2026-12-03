"""Graph, analytics, shortest path, what-if and link prediction."""

from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from pydantic import BaseModel

from app import analysis
from app.audit import audited
from app.database import get_db
from app.graph import analyse, build_graph, can_see_entity, shortest_path, to_cytoscape
from app.models import User
from app.schemas import (
    AnalyticsResponse,
    GraphResponse,
    PathResponse,
    PredictionOut,
    PredictionResponse,
    WhatIfRequest,
    WhatIfResponse,
)

router = APIRouter(prefix="/api/graph", tags=["graph"])


@router.get("", response_model=GraphResponse)
def get_graph(
    center: int | None = Query(default=None),
    depth: int = Query(default=2, ge=1, le=3),
    date_from: date | None = Query(default=None, alias="from"),
    date_to: date | None = Query(default=None, alias="to"),
    types: str | None = Query(default=None, description="comma-separated entity types"),
    user: User = Depends(audited("read", "graph")),
    db: Session = Depends(get_db),
) -> GraphResponse:
    """REAL - W2, F3a. Agency-scoped, date-filtered Cytoscape elements.

    The first endpoint off the stubs. Returns an empty graph until seed.py
    lands; that is correct, not a failure.
    """
    if center is not None and not can_see_entity(db, user, center):
        # Same answer whether it is missing or simply not theirs.
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"no entity with id {center}",
        )

    graph = build_graph(
        db,
        user,
        center_id=center,
        depth=depth,
        date_from=date_from,
        date_to=date_to,
        types=[t.strip() for t in types.split(",") if t.strip()] if types else None,
    )
    elements = to_cytoscape(graph)
    return GraphResponse(
        nodes=elements["nodes"],
        edges=elements["edges"],
        center_id=center,
        depth=depth,
        truncated=graph.graph["truncated"],
    )


@router.get("/analytics", response_model=AnalyticsResponse)
def get_analytics(
    center: int | None = Query(default=None),
    depth: int = Query(default=2, ge=1, le=3),
    user: User = Depends(audited("analytics", "graph")),
    db: Session = Depends(get_db),
) -> AnalyticsResponse:
    """REAL - W4, F5. Centrality and communities over the caller's own view.

    Computed on the scoped graph, not the whole network: an investigator's
    "most central person" should be the most central person they are allowed
    to see, which is also the only number they could act on.
    """
    if center is not None and not can_see_entity(db, user, center):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"no entity with id {center}",
        )
    result = analyse(build_graph(db, user, center_id=center, depth=depth))
    return AnalyticsResponse(**result)


@router.get("/path", response_model=PathResponse)
def get_path(
    from_id: int = Query(alias="from"),
    to_id: int = Query(alias="to"),
    user: User = Depends(audited("path", "graph")),
    db: Session = Depends(get_db),
) -> PathResponse:
    """REAL - W4, F5. Shortest path across the caller's own view.

    Both endpoints must be visible, and an invisible one gives the same 404 as
    a missing one. A path is only meaningful through edges the caller can see,
    so a route that exists for an admin may genuinely not exist here.
    """
    for entity_id in (from_id, to_id):
        if not can_see_entity(db, user, entity_id):
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"no entity with id {entity_id}",
            )
    return PathResponse(**shortest_path(build_graph(db, user), from_id, to_id))


@router.post("/whatif", response_model=WhatIfResponse)
def what_if(
    payload: WhatIfRequest,
    user: User = Depends(audited("whatif", "graph")),
    db: Session = Depends(get_db),
) -> WhatIfResponse:
    """REAL - Network impact simulation over the caller's scoped graph."""
    for entity_id in payload.remove_entity_ids:
        if not can_see_entity(db, user, entity_id):
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"no entity with id {entity_id}",
            )
    graph = build_graph(db, user)
    return WhatIfResponse(**analysis.what_if(graph, payload.remove_entity_ids))


@router.get("/predict", response_model=PredictionResponse)
def predict_links(
    entity_id: int = Query(),
    k: int = Query(default=5, ge=1, le=20),
    user: User = Depends(audited("predict", "graph")),
    db: Session = Depends(get_db),
) -> PredictionResponse:
    """REAL - Likely-but-absent links over the caller's scoped graph."""
    if not can_see_entity(db, user, entity_id):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"no entity with id {entity_id}",
        )
    graph = build_graph(db, user)
    return PredictionResponse(
        entity_id=entity_id,
        predictions=[PredictionOut(**p) for p in analysis.predict_links(graph, entity_id, k)],
    )


class ConnectProbabilityRequest(BaseModel):
    entity_a_id: int
    entity_b_id: int


@router.get("/common-links")
def get_common_links(
    a: int = Query(),
    b: int = Query(),
    user: User = Depends(audited("common_links", "graph")),
    db: Session = Depends(get_db),
) -> dict:
    """Find shared intermediaries and shortest path between two visible entities."""
    for eid in (a, b):
        if not can_see_entity(db, user, eid):
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"no entity with id {eid}")
    graph = build_graph(db, user)
    return analysis.common_links(graph, a, b)


@router.post("/connect-probability")
def post_connect_probability(
    payload: ConnectProbabilityRequest,
    user: User = Depends(audited("connect_probability", "graph")),
    db: Session = Depends(get_db),
) -> dict:
    """Compute calibrated probability (0-1) that two incidents or entities are connected."""
    for eid in (payload.entity_a_id, payload.entity_b_id):
        if not can_see_entity(db, user, eid):
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"no entity with id {eid}")
    graph = build_graph(db, user)
    return analysis.connect_probability(graph, payload.entity_a_id, payload.entity_b_id)
