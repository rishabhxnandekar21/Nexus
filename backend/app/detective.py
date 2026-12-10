"""Detective AI: Scoped evidence synthesis, narrative reconstruction, gap detection & lead proposals.

All outputs are read-only or saved strictly as `CaseTask(status="proposed")` so human
investigators remain in control at Gate 4. Never emits raw SQL or bypasses agency scoping.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app import analysis, llm
from app.graph import build_graph, can_see_entity
from app.models import (
    CaseFile,
    CaseNote,
    CaseTask,
    CaseWorkflow,
    Entity,
    IngestJob,
    ResolutionCandidate,
    User,
)
from app.routers.map import resolve_coords

# How much of the case the narrative hands to the model. Sized for a real case
# (dozens of links) while staying a small prompt.
MAX_EVENTS = 60
MAX_NOTES = 5


def _rank_file_snippets(files: list[CaseFile], query: str | None, limit: int = 4) -> list[dict]:
    chunks: list[dict] = []
    for cf in files:
        text = (cf.raw_text or "").strip()
        if not text:
            continue
        # Split into compact ~450-char chunks
        for idx in range(0, min(len(text), 4500), 450):
            part = text[idx : idx + 450].strip()
            if part:
                chunks.append({"file_id": cf.id, "filename": cf.filename, "text": part})

    if not chunks:
        return []
    if not query or not query.strip():
        return chunks[:limit]

    try:
        from sklearn.feature_extraction.text import TfidfVectorizer
        from sklearn.metrics.pairwise import cosine_similarity

        docs = [query.strip()] + [c["text"] for c in chunks]
        mat = TfidfVectorizer(stop_words="english").fit_transform(docs)
        sims = cosine_similarity(mat[0:1], mat[1:]).flatten()
        ranked = sorted(zip(sims, chunks), key=lambda pair: pair[0], reverse=True)
        return [{**c, "score": round(float(s), 3)} for s, c in ranked[:limit]]
    except Exception:
        q_words = {w for w in query.lower().split() if len(w) > 2}
        scored = []
        for c in chunks:
            overlap = sum(1 for w in q_words if w in c["text"].lower())
            scored.append((overlap, c))
        scored.sort(key=lambda pair: pair[0], reverse=True)
        return [{**c, "score": float(s)} for s, c in scored[:limit]]


def timeline_events_from_graph(graph) -> list[dict[str, Any]]:
    """One dated event per stored relationship, in its stored src -> dst direction.

    graph.edges() on the undirected NetworkX graph yields (u, v) in node-insertion
    order, which is not the direction the relationship was recorded in, and a pair
    joined by several relationships is a single edge. Both facts used to reach the
    LLM as-is (on the final audit dataset 48 of 71 events named the wrong subject
    and object, e.g. a payee as the payer). `rels` on each edge keeps every
    relationship with its own direction, type, confidence and dates.
    """
    events: list[dict[str, Any]] = []
    for u, v, attrs in graph.edges(data=True):
        rels = attrs.get("rels") or [{
            "id": attrs.get("id"), "src_id": u, "dst_id": v, "rel_type": attrs.get("rel_type"),
            "confidence": attrs.get("confidence"), "valid_from": attrs.get("valid_from"),
            "valid_to": attrs.get("valid_to"), "source_case": attrs.get("source_case"),
        }]
        for rel in rels:
            src, dst = rel["src_id"], rel["dst_id"]
            events.append(
                {
                    "date": str(rel.get("valid_from") or ""),
                    "rel_id": rel.get("id"),
                    "src_id": src,
                    "src_name": graph.nodes[src].get("name", str(src)),
                    "rel_type": rel.get("rel_type") or "linked_to",
                    "dst_id": dst,
                    "dst_name": graph.nodes[dst].get("name", str(dst)),
                    "source_case": rel.get("source_case"),
                    "confidence": 1.0 if rel.get("confidence") is None else rel["confidence"],
                    "valid_to": str(rel.get("valid_to") or "") or None,
                }
            )
    events.sort(key=lambda e: e["date"])
    return events


def assemble_case_context(db: Session, user: User, case_id: int, query: str | None = None) -> dict[str, Any]:
    """Build agency-scoped case context across graph, files, notes, tasks, and pending queues."""
    case_entity = db.get(Entity, case_id)
    if case_entity is None or case_entity.is_deleted or not can_see_entity(db, user, case_id):
        raise ValueError(f"case {case_id} is not visible")

    wf = db.scalar(select(CaseWorkflow).where(CaseWorkflow.case_entity_id == case_id))
    graph = build_graph(db, user, center_id=case_id, depth=2)

    timeline_events = timeline_events_from_graph(graph)

    file_stmt = select(CaseFile).where(CaseFile.case_entity_id == case_id).order_by(CaseFile.created_at.desc())
    if user.role != "admin":
        file_stmt = file_stmt.where(CaseFile.agency_id == user.agency_id)
    files = list(db.scalars(file_stmt).all())
    snippets = _rank_file_snippets(files, query)

    notes = list(
        db.scalars(select(CaseNote).where(CaseNote.case_entity_id == case_id).order_by(CaseNote.created_at.desc())).all()
    )
    tasks = list(
        db.scalars(select(CaseTask).where(CaseTask.case_entity_id == case_id).order_by(CaseTask.created_at.desc())).all()
    )

    node_ids = list(graph.nodes)
    pending_er = []
    if node_ids:
        er_rows = db.scalars(
            select(ResolutionCandidate).where(
                ResolutionCandidate.status == "pending",
                or_(
                    ResolutionCandidate.entity_a_id.in_(node_ids),
                    ResolutionCandidate.entity_b_id.in_(node_ids),
                ),
            )
        ).all()
        for r in er_rows:
            pending_er.append({"candidate_id": r.id, "entity_a_id": r.entity_a_id, "entity_b_id": r.entity_b_id, "score": r.score})

    job_stmt = select(IngestJob).where(IngestJob.target_case_id == case_id, IngestJob.status == "pending_approval")
    if user.role != "admin":
        job_stmt = job_stmt.where(IngestJob.agency_id == user.agency_id)
    pending_ingest = [{"job_id": j.id, "filename": j.filename, "score": j.authenticity_score} for j in db.scalars(job_stmt).all()]

    predicted = analysis.predict_links(graph, case_id, k=3)
    citations = [
        {
            "id": nid,
            "name": attrs.get("name", str(nid)),
            "entity_type": attrs.get("entity_type", "entity"),
            "source_ref": attrs.get("source_ref"),
        }
        for nid, attrs in list(graph.nodes(data=True))[:15]
    ]

    return {
        "case": case_entity,
        "workflow": wf,
        "graph": graph,
        "timeline_events": timeline_events,
        "files": files,
        "snippets": snippets,
        "notes": notes,
        "tasks": tasks,
        "pending_er": pending_er,
        "pending_ingest": pending_ingest,
        "predicted_links": predicted,
        "citations": citations,
    }


def _deterministic_narrative(ctx: dict[str, Any]) -> str:
    case_ent: Entity = ctx["case"]
    wf: CaseWorkflow | None = ctx["workflow"]
    events: list[dict] = ctx["timeline_events"]
    files: list[CaseFile] = ctx["files"]
    notes: list[CaseNote] = ctx["notes"]
    graph = ctx["graph"]

    lines = [
        f"Case '{case_ent.name}' ([Entity #{case_ent.id}]) is currently in '{wf.stage if wf else 'intake'}' stage "
        f"(priority: {wf.priority if wf else 'medium'}) with {graph.number_of_nodes()} linked entities and {graph.number_of_edges()} visible relationships."
    ]
    if events:
        # Previously only the 10 EARLIEST events were included, so as a case grew
        # every newer piece of evidence silently fell out of the AI's context.
        # Keep the most recent MAX_EVENTS (still printed oldest-first).
        shown = events[-MAX_EVENTS:]
        lines.append("Chronological reconstruction"
                     + (f" (most recent {len(shown)} of {len(events)} links):" if len(events) > len(shown) else ":"))
        for ev in shown:
            lines.append(
                f"- {ev['date']}: {ev['src_name']} ([Entity #{ev['src_id']}]) {ev['rel_type'].replace('_', ' ')} "
                f"{ev['dst_name']} ([Entity #{ev['dst_id']}])"
                + (f" via {ev['source_case']}" if ev.get("source_case") else "")
                + f" [confidence {ev.get('confidence')}"
                + (f", ended {ev['valid_to']}" if ev.get("valid_to") else "")
                + "]."
            )
    else:
        lines.append("No dated relationship records are linked inside your agency scope yet.")

    if files:
        lines.append("Attached documentary evidence: " + ", ".join(f"[File: {f.filename}]" for f in files[:6]) + ".")
    if notes:
        # Notes carry the investigator's decisions (a disproved theory, a cleared
        # suspect). One note was not enough for the AI to follow a revision.
        lines.append("Investigator notes, newest first:")
        for n in notes[:MAX_NOTES]:
            lines.append(f"- ({n.note_type}, {n.created_at:%Y-%m-%d}) \"{n.content[:400]}\"")
    return "\n".join(lines)


def reconstruct_narrative(db: Session, user: User, case_id: int) -> dict[str, Any]:
    ctx = assemble_case_context(db, user, case_id)
    base_narrative = _deterministic_narrative(ctx)
    mode = "deterministic"

    if llm.available():
        try:
            prompt = (
                "You are Detective AI inside a sovereign law-enforcement system. "
                "Reconstruct a factual, chronological investigative narrative using ONLY the verified case facts below. "
                "Cite entities using [Entity #id] and files using [File: filename]. "
                "Do NOT invent any names, dates, or accusations.\n\n"
                f"{base_narrative}\n\n"
                + (
                    "Evidence Excerpts:\n"
                    + "\n".join(f"[{s['filename']}]: {s['text']}" for s in ctx["snippets"][:3])
                    if ctx["snippets"]
                    else ""
                )
            )
            generated = llm._call_gemini(prompt).strip()
            if generated:
                base_narrative = generated
                mode = "llm"
        except Exception:
            pass

    return {
        "case_id": case_id,
        "narrative": base_narrative,
        "timeline_events": ctx["timeline_events"],
        "citations": ctx["citations"],
        "mode": mode,
    }


def analyze_gaps_and_leads(db: Session, user: User, case_id: int) -> dict[str, Any]:
    """Identify evidence gaps & propose human-gated next steps as `CaseTask(status='proposed')`."""
    ctx = assemble_case_context(db, user, case_id)
    case_ent: Entity = ctx["case"]
    graph = ctx["graph"]
    files: list[CaseFile] = ctx["files"]

    gaps: list[dict[str, str]] = []
    proposals: list[dict[str, str]] = []

    # Rule 1: Missing geospatial anchor
    has_geo = resolve_coords(case_ent) is not None or any(
        attrs.get("entity_type") == "location" and attrs.get("latitude") is not None
        for _, attrs in graph.nodes(data=True)
    )
    if not has_geo:
        gaps.append({"severity": "medium", "gap": "No verified geospatial coordinates or location node linked to this case."})
        proposals.append({
            "title": "Geocode incident scene and attach location coordinates",
            "rationale": "Case lacks mapped coordinates for spatial hotspot & proximity analysis.",
        })

    # Rule 2: Missing attached documentary evidence
    if not files:
        gaps.append({"severity": "high", "gap": "No documentary evidence files (FIR, CDR, or witness statement) attached."})
        proposals.append({
            "title": "Attach primary FIR / witness statement / evidence file",
            "rationale": "Case currently has 0 attached records in case_files.",
        })

    # Rule 3: Low-degree suspect/person nodes missing contact or registry identifiers
    for nid, attrs in graph.nodes(data=True):
        if attrs.get("entity_type") == "person":
            neighbor_types = {graph.nodes[nb].get("entity_type") for nb in graph.neighbors(nid)}
            if not (neighbor_types & {"phone", "vehicle", "location"}):
                gaps.append({
                    "severity": "medium",
                    "gap": f"Person '{attrs.get('name')}' (#{nid}) has no linked phone, vehicle, or registered location.",
                })
                proposals.append({
                    "title": f"Request CDR & RTO check for {attrs.get('name')} (#{nid})",
                    "rationale": "Subject lacks telecom or vehicle registry corroboration in visible scope.",
                })
                if len(proposals) >= 5:
                    break

    # Rule 4: Pending ER duplicates
    for er in ctx["pending_er"]:
        gaps.append({
            "severity": "high",
            "gap": f"Unreviewed duplicate identity candidate #{er['candidate_id']} (score {er['score']:.0%}) affects this network.",
        })
        proposals.append({
            "title": f"Review pending Entity Resolution pair #{er['candidate_id']}",
            "rationale": "Human confirmation needed to unify duplicate records without auto-merging.",
        })

    # Rule 5: Pending staged ingestions
    for job in ctx["pending_ingest"]:
        gaps.append({
            "severity": "medium",
            "gap": f"Staged file '{job['filename']}' (authenticity {job['score']:.0%}) awaits human approval.",
        })
        proposals.append({
            "title": f"Review staged upload '{job['filename']}' (Job #{job['job_id']})",
            "rationale": "Data Intelligence staging job is waiting at Gate 1 before DB commit.",
        })

    # Rule 6: Structural link suggestions
    for pred in ctx["predicted_links"][:2]:
        proposals.append({
            "title": f"Verify structural lead to '{pred['target_name']}' (#{pred['target_entity_id']})",
            "rationale": f"Shares {', '.join(pred['shared_neighbour_names'])} (Adamic-Adar {pred['adamic_adar']}).",
        })

    existing_titles = {
        t.title.strip().lower()
        for t in ctx["tasks"]
        if t.status in ("proposed", "open", "completed")
    }
    created_tasks: list[dict] = []
    for p in proposals[:5]:
        if p["title"].strip().lower() in existing_titles:
            continue
        task = CaseTask(
            case_entity_id=case_id,
            title=p["title"][:240],
            rationale=p["rationale"],
            status="proposed",
            source="detective_ai",
            created_by=user.id,
        )
        db.add(task)
        db.flush()
        existing_titles.add(p["title"].strip().lower())
        created_tasks.append(
            {
                "id": task.id,
                "title": task.title,
                "rationale": task.rationale,
                "status": task.status,
                "source": task.source,
            }
        )

    summary = (
        f"Identified {len(gaps)} evidence gap(s) and proposed {len(created_tasks)} new investigative step(s) for human review."
    )
    mode = "deterministic"
    if llm.available() and (gaps or proposals):
        try:
            prompt = (
                "Summarize these investigative evidence gaps and recommended leads in 3 concise sentences "
                "for a human investigator. Do not invent facts.\n"
                f"Case: {case_ent.name}\nGaps: {gaps}\nProposals: {proposals[:5]}"
            )
            ans = llm._call_gemini(prompt).strip()
            if ans:
                summary = ans
                mode = "llm"
        except Exception:
            pass

    return {
        "case_id": case_id,
        "summary": summary,
        "gaps": gaps,
        "proposed_leads": created_tasks,
        "citations": ctx["citations"],
        "mode": mode,
    }


def chat_with_case(
    db: Session,
    user: User,
    case_id: int,
    question: str,
    history: list[dict[str, str]] | None = None,
) -> dict[str, Any]:
    ctx = assemble_case_context(db, user, case_id, query=question)
    q = question.strip()
    q_lower = q.lower()

    matching_nodes = [
        c for c in ctx["citations"] if any(w in c["name"].lower() for w in q_lower.split() if len(w) >= 3)
    ] or ctx["citations"][:5]

    mode = "deterministic"
    answer_parts: list[str] = []
    if matching_nodes:
        answer_parts.append(
            "Relevant case records: " + ", ".join(f"{c['name']} ([Entity #{c['id']}])" for c in matching_nodes[:5]) + "."
        )
    if ctx["snippets"]:
        top_s = ctx["snippets"][0]
        answer_parts.append(f"From [File: {top_s['filename']}]: \"{top_s['text'][:220]}…\"")
    if "gap" in q_lower or "missing" in q_lower or "next" in q_lower:
        gap_res = analyze_gaps_and_leads(db, user, case_id)
        if gap_res["gaps"]:
            answer_parts.append("Key gap(s): " + "; ".join(g["gap"] for g in gap_res["gaps"][:3]))
    if not answer_parts:
        answer_parts.append(_deterministic_narrative(ctx))

    answer = " ".join(answer_parts)

    if llm.available():
        try:
            hist_txt = "\n".join(f"{h.get('role', 'user')}: {h.get('text', '')}" for h in (history or [])[-4:])
            context_txt = _deterministic_narrative(ctx)
            snip_txt = "\n".join(f"[{s['filename']}]: {s['text']}" for s in ctx["snippets"][:3])
            prompt = (
                "You are Detective AI assisting an investigator on one case. Answer strictly from the case context below, "
                "cite entities as [Entity #id], and clearly distinguish verified facts from suggestions.\n\n"
                f"Case Context:\n{context_txt}\n{snip_txt}\n\n"
                f"Recent Chat:\n{hist_txt}\n\nQuestion: {q}"
            )
            generated = llm._call_gemini(prompt).strip()
            if generated:
                answer = generated
                mode = "llm"
        except Exception:
            pass

    return {
        "case_id": case_id,
        "answer": answer,
        "citations": matching_nodes[:8],
        "file_snippets": ctx["snippets"][:3],
        "mode": mode,
    }
