"""Natural-language query and case brief. F10.

The LLM turns a question into filters. **This module runs the query**, against
the caller's own agency scope, and the LLM never sees a connection string. An
investigator asking a question therefore cannot be handed data their role does
not entitle them to, however the question is phrased.
"""

from collections import Counter
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app import analysis, detective, llm
from app.audit import audited
from app.database import get_db
from app.graph import build_graph, can_see_entity, entity_scope, relationship_scope
from app.models import Agency, CaseFile, Entity, Relationship, User
from app.patterns import detect_and_store_patterns
from app.schemas import (
    BriefRequest,
    BriefResponse,
    NLQueryFilters,
    NLQueryRequest,
    NLQueryResponse,
)

router = APIRouter(prefix="/api/query", tags=["query"])

RESULT_CAP = 200


def _run_filters(db: Session, user: User, filters: dict) -> list[Entity]:
    """Execute validated filters. Agency scoping is applied first and always.

    entity_scope and relationship_scope return None for an admin, meaning "no
    restriction" - so the predicate is only attached when there is one.
    `.where(None)` matches nothing in SQLAlchemy 2.x, which silently gave an
    admin an empty result set the first time this was written.
    """
    stmt = select(Entity).where(Entity.is_deleted.is_(False))
    scope = entity_scope(user)
    if scope is not None:
        stmt = stmt.where(scope)

    if filters.get("entity_types"):
        stmt = stmt.where(Entity.entity_type.in_(filters["entity_types"]))

    if filters.get("name_contains"):
        stmt = stmt.where(Entity.name.ilike(f"%{filters['name_contains']}%"))

    if filters.get("agency_codes"):
        stmt = stmt.where(Entity.agency_id.in_(
            select(Agency.id).where(Agency.code.in_(filters["agency_codes"]))))

    # A relationship or date filter is a question about edges, so it narrows to
    # entities that actually take part in a matching one. Dates use the same
    # overlap test as the graph - an open-ended link that began earlier is still
    # true inside a later window.
    rel_types = filters.get("rel_types")
    date_from = filters.get("date_from")
    date_to = filters.get("date_to")
    if rel_types or date_from or date_to:
        edges = select(Relationship)
        rel_scope = relationship_scope(user)
        if rel_scope is not None:
            edges = edges.where(rel_scope)
        if rel_types:
            edges = edges.where(Relationship.rel_type.in_(rel_types))
        if date_to:
            edges = edges.where(Relationship.valid_from <= date.fromisoformat(date_to))
        if date_from:
            edges = edges.where(or_(Relationship.valid_to.is_(None),
                                    Relationship.valid_to >= date.fromisoformat(date_from)))
        sub = edges.subquery()
        stmt = stmt.where(or_(
            Entity.id.in_(select(sub.c.src_entity_id)),
            Entity.id.in_(select(sub.c.dst_entity_id)),
        ))

    return list(db.scalars(stmt.order_by(Entity.id).limit(RESULT_CAP)))


@router.post("/nl", response_model=NLQueryResponse)
def natural_language(
    payload: NLQueryRequest,
    user: User = Depends(audited("nl_query", "query")),
    db: Session = Depends(get_db),
) -> NLQueryResponse:
    """Ask in plain English. The model only ever returns filters."""
    filters, interpretation, from_cache = llm.interpret(payload.question)
    # No filters means the question could not be narrowed down. Returning every
    # record in scope would look like an answer while being none - the honest
    # response is an empty result and a sentence saying why.
    matches = _run_filters(db, user, filters) if filters else []
    names = [e.name for e in matches]

    # A cached answer is kept for its phrasing, but the counts are always
    # recomputed here, so nothing on screen is a number from a recording.
    answer = llm.compose_answer(payload.question, filters, names, len(matches))
    if from_cache:
        phrasing = llm.cached_answer(payload.question)
        if phrasing:
            answer = f"{phrasing} {answer}"

    return NLQueryResponse(
        interpretation=interpretation,
        filters=NLQueryFilters(**filters),
        answer=answer,
        entity_ids=[e.id for e in matches],
        from_cache=from_cache,
    )


class ChatQueryRequest(BaseModel):
    question: str = Field(min_length=1, max_length=500)
    case_id: int | None = None
    history: list[dict[str, str]] = Field(default_factory=list)


@router.post("/chat")
def investigative_chat(
    payload: ChatQueryRequest,
    user: User = Depends(audited("chat_query", "query")),
    db: Session = Depends(get_db),
) -> dict:
    """Data-aware investigative chatbot: supports case context + global scoped search."""
    if payload.case_id is not None and can_see_entity(db, user, payload.case_id):
        case_res = detective.chat_with_case(db, user, payload.case_id, payload.question, payload.history)
        return {
            "answer": case_res["answer"],
            "interpretation": f"Case #{payload.case_id} Detective AI",
            "citations": case_res["citations"],
            "file_hits": case_res["file_snippets"],
            "patterns": [],
            "connection": None,
            "from_cache": case_res["mode"] != "llm",
        }

    q = payload.question.strip()
    q_lower = q.lower()

    # 1. Search matching entities/cases via scoped filters + keyword fallback
    filters, interpretation, from_cache = llm.interpret(q)
    matches = _run_filters(db, user, filters) if filters else []
    if not matches:
        words = [w for w in q.replace("?", "").split() if len(w) >= 3]
        if words:
            stmt = select(Entity).where(Entity.is_deleted.is_(False))
            scope = entity_scope(user)
            if scope is not None:
                stmt = stmt.where(scope)
            stmt = stmt.where(or_(*[Entity.name.ilike(f"%{w}%") for w in words[:4]])).limit(15)
            matches = list(db.scalars(stmt).all())

    # 2. Search uploaded case files text
    file_hits = []
    if len(q) >= 3:
        f_stmt = select(CaseFile).where(CaseFile.raw_text.ilike(f"%{q[:60]}%")).limit(5)
        if user.role != "admin":
            f_stmt = f_stmt.where(CaseFile.agency_id == user.agency_id)
        file_hits = [
            {"id": f.id, "case_entity_id": f.case_entity_id, "filename": f.filename}
            for f in db.scalars(f_stmt).all()
        ]

    # 3. Check if user asked about patterns or common links
    pattern_hits = []
    if any(k in q_lower for k in ("pattern", "hotspot", "accident", "cluster", "trend")):
        pattern_hits = detect_and_store_patterns(db, user)[:4]

    common_info = None
    if len(matches) >= 2 and any(k in q_lower for k in ("link", "connect", "common", "between", "root", "probab")):
        graph = build_graph(db, user, cap=False)
        common_info = analysis.connect_probability(graph, matches[0].id, matches[1].id)

    citations = [
        {"id": e.id, "name": e.name, "entity_type": e.entity_type, "source_ref": e.source_ref}
        for e in matches[:8]
    ]

    parts = []
    if matches:
        parts.append(
            f"Found {len(matches)} matching record(s): "
            + ", ".join(f"{e.name} ({e.entity_type} #{e.id})" for e in matches[:5])
            + "."
        )
    if file_hits:
        parts.append(
            "Matched uploaded case file(s): "
            + ", ".join(f"{f['filename']} (Case #{f['case_entity_id']})" for f in file_hits)
            + "."
        )
    if common_info:
        pct = round(common_info["probability"] * 100, 1)
        parts.append(
            f"Estimated connection probability between {matches[0].name} and {matches[1].name}: {pct}%."
        )
    if pattern_hits:
        parts.append(
            "Detected patterns: " + "; ".join(p["title"] for p in pattern_hits) + "."
        )
    if not parts:
        parts.append("No matching cases, people, or documents were found in your agency scope.")

    return {
        "answer": " ".join(parts),
        "interpretation": interpretation,
        "citations": citations,
        "file_hits": file_hits,
        "patterns": pattern_hits,
        "connection": common_info,
        "from_cache": from_cache,
    }


def _facts(db: Session, user: User, entity: Entity) -> str:
    """A readable summary of the entity's real network, for the model to polish.

    Assembled from the scoped graph, so a brief cannot mention a connection the
    reader is not entitled to see. Doubles as the offline brief.
    """
    graph = build_graph(db, user, center_id=entity.id, depth=2)
    if not graph.has_node(entity.id):
        return f"{entity.name} has no connections visible to you."

    direct = list(graph.neighbors(entity.id))
    kinds = Counter(graph.nodes[n].get("entity_type") for n in direct)
    # Every stored relationship, not one per neighbour: a pair joined by an
    # `owns` and four `transacted_with` links is one graph edge carrying five.
    def _rels_of(n: int) -> list[dict]:
        edge = graph[entity.id][n]
        return edge.get("rels") or [edge]

    rels = Counter(r.get("rel_type") for n in direct for r in _rels_of(n))

    starts = [graph[entity.id][n].get("valid_from") for n in direct]
    starts = sorted(d for d in starts if d)

    # Who matters structurally, measured on the two-hop neighbourhood rather
    # than the whole network, so the number reflects this entity's own context.
    import networkx as nx
    if graph.number_of_nodes() >= 3:
        central = sorted(nx.betweenness_centrality(graph).items(),
                         key=lambda kv: kv[1], reverse=True)
        notable = [graph.nodes[n].get("name") for n, score in central
                   if n != entity.id and score > 0][:3]
    else:
        notable = []

    # Name each direct link, with its confidence and evidence reference. A count
    # alone ("1 suspect in") let the model attach two-hop phone numbers to the
    # subject and could not say how strong or how current each link was.
    direct_lines = []
    for n in direct[:15]:
        for rel in _rels_of(n):
            conf = rel.get("confidence")
            ended = f", ended {rel.get('valid_to')}" if rel.get("valid_to") else ""
            ref = f", evidence: {rel.get('source_case')}" if rel.get("source_case") else ""
            # Spell out who is the subject and who the object, from the stored
            # direction. The old "type -> name" read the same for a payer and a payee.
            src = rel.get("src_id", entity.id)
            dst = rel.get("dst_id", n)
            direct_lines.append(
                f"{graph.nodes[src].get('name')} --{str(rel.get('rel_type', 'linked')).replace('_', ' ')}--> "
                f"{graph.nodes[dst].get('name')} "
                f"({graph.nodes[n].get('entity_type')} is the other party; from {rel.get('valid_from')}{ended}; "
                f"confidence {conf}{ref})"
            )

    lines = [
        f"{entity.name} is a {entity.entity_type} recorded by "
        f"{graph.nodes[entity.id].get('agency_code')}.",
        f"It has {len(direct)} direct connection{'s' if len(direct) != 1 else ''}: "
        + ", ".join(f"{n} {k}" for k, n in kinds.most_common()) + ".",
        "Those connections are "
        + ", ".join(f"{n} {r.replace('_', ' ')}" for r, n in rels.most_common()) + ".",
        "Direct links: " + "; ".join(direct_lines) + ".",
        f"The two-hop network around it holds {graph.number_of_nodes()} records "
        f"and {graph.number_of_edges()} links.",
    ]
    if starts:
        lines.append(f"Its connections run from {starts[0]} to {starts[-1]}.")
    if notable:
        lines.append("Records two hops away (NOT directly linked to the subject) that are "
                     "structurally significant in this network: " + ", ".join(notable) + ".")

    # Links that were refuted are excluded from the graph above; say so, so the
    # brief neither repeats a disproved suspicion nor silently forgets it.
    refuted = db.execute(
        select(Relationship).where(
            or_(Relationship.src_entity_id == entity.id, Relationship.dst_entity_id == entity.id),
            Relationship.confidence <= 0,
        )
    ).scalars().all()
    r_scope_ok = [r for r in refuted if user.role == "admin" or r.agency_id == user.agency_id]
    if r_scope_ok:
        names = dict(db.execute(select(Entity.id, Entity.name).where(
            Entity.id.in_({r.src_entity_id for r in r_scope_ok} | {r.dst_entity_id for r in r_scope_ok}))).all())
        lines.append("Previously recorded links that have since been REFUTED (confidence set to 0): "
                     + "; ".join(f"{names.get(r.src_entity_id)} {r.rel_type.replace('_', ' ')} "
                                 f"{names.get(r.dst_entity_id)}" for r in r_scope_ok) + ".")
    return " ".join(lines)


@router.post("/brief", response_model=BriefResponse)
def brief(
    payload: BriefRequest,
    user: User = Depends(audited("case_brief", "entity")),
    db: Session = Depends(get_db),
) -> BriefResponse:
    """A written summary of one entity's network."""
    if not can_see_entity(db, user, payload.entity_id):
        # Same 404 for "does not exist" and "exists in another agency", so a
        # brief request cannot be used to probe for records.
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"no entity with id {payload.entity_id}",
        )
    entity = db.get(Entity, payload.entity_id)
    text, from_cache = llm.write_brief(entity.name, _facts(db, user, entity))
    return BriefResponse(entity_id=entity.id, brief=text, from_cache=from_cache)
