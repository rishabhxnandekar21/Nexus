"""Comprehensive tests covering Phases 1A, 1B, 2, 3, and 4 (all 4 Human Sovereignty Gates)."""

from datetime import date

import networkx as nx
import pytest
from fastapi import HTTPException

from app import analysis, blockchain, connectors, detective, ingest, patterns, resolution
from app.models import Agency, CaseFile, CaseTask, DetectedPattern, Entity, IngestJob, Relationship, User
from app.routers import cases as cases_router
from app.routers import graph as graph_router
from app.routers import ingest as ingest_router
from app.routers import patterns as patterns_router
from app.routers import query as query_router
from app.routers import stats as stats_router


@pytest.fixture
def world(db, monkeypatch):
    # Prevent route handlers' db.commit() from committing the rolled-back test transaction.
    monkeypatch.setattr(db, "commit", db.flush)

    police = Agency(name="Phase Central Bureau", code="P_POLICE")
    telecom = Agency(name="Phase Telecom Bureau", code="P_TELECOM")
    db.add_all([police, telecom])
    db.flush()

    admin = User(username="p_admin", password_hash="x", role="admin", agency_id=police.id)
    officer = User(username="p_officer", password_hash="x", role="investigator", agency_id=police.id)
    tel_officer = User(username="p_telecom", password_hash="x", role="investigator", agency_id=telecom.id)
    db.add_all([admin, officer, tel_officer])
    db.flush()

    return {"police": police, "telecom": telecom, "admin": admin, "officer": officer, "tel_officer": tel_officer}


def test_phase1a_soft_delete_and_agency_reject_and_blockchain_status(db, world, monkeypatch):
    active = Entity(entity_type="person", name="Active Person", agency_id=world["police"].id, is_shared=False)
    deleted = Entity(
        entity_type="person", name="Deleted Person", agency_id=world["police"].id, is_shared=False, is_deleted=True
    )
    db.add_all([active, deleted])
    db.flush()

    # Soft-deleted entities must stay out of NL query and stats
    hits = query_router._run_filters(db, world["admin"], {"name_contains": "Person"})
    assert [e.id for e in hits] == [active.id]

    st = stats_router.stats(world["admin"], db)
    assert st.entities == 1

    # Cross-agency reject returns 403
    job = IngestJob(
        filename="secret.txt",
        detected_format="txt",
        detected_domain="police_fir",
        status="pending_approval",
        agency_id=world["police"].id,
    )
    db.add(job)
    db.flush()
    with pytest.raises(HTTPException) as exc:
        ingest_router.reject_job(job.id, world["tel_officer"], db)
    assert exc.value.status_code == 403

    # Unreachable Hardhat RPC reports 'rpc_unreachable' rather than claiming 'verified'
    monkeypatch.setenv("BLOCKCHAIN_RPC_URL", "http://127.0.0.1:59999")
    ok, state = blockchain.verify_anchor_detailed(
        "a" * 64, 1, "test", "0x" + "b" * 64, merkle_root="a" * 64, merkle_proof=[], chain_network="hardhat-evm"
    )
    assert ok is True
    assert state == "rpc_unreachable"


def test_phase1b_connectors_edge_inference_and_human_editable_staging(db, world):
    # CSV row extraction infers edges between caller/callee and person/vehicle
    rows = [{"person": "Asha Mehta", "plate": "GJ-01-AB-1111", "city": "Ahmedabad", "date": "2026-05-01"}]
    extracted = ingest._extract_from_rows(rows, "vehicle_registry")
    assert len(extracted["entities"]) >= 3
    assert any(r["rel_type"] == "owns" for r in extracted["relationships"])

    # Connector sync creates pending_approval job WITHOUT writing live entities
    job_out = ingest_router.sync_connector("police_fir", None, world["officer"], db)
    assert job_out["status"] == "pending_approval"
    assert db.query(Entity).count() == 0

    # Gate 1: Human edits entity name and explicitly keeps is_shared=False
    edited_entities = list(job_out["staged_payload"]["entities"])
    edited_entities[1] = {**edited_entities[1], "name": "Vikram Solanki (Verified)"}
    decision = ingest_router.ApproveIngestRequest(
        is_shared=False, entities=edited_entities, relationships=job_out["staged_payload"]["relationships"]
    )
    approved = ingest_router.approve_job(job_out["id"], decision, world["officer"], db)
    assert approved["status"] == "approved"

    names = {e.name: e.is_shared for e in db.query(Entity).all()}
    assert "Vikram Solanki (Verified)" in names
    assert names["Vikram Solanki (Verified)"] is False


def test_phase2_case_board_lifecycle_tasks_and_closure_gate(db, world):
    created = cases_router.create_case(
        cases_router.CaseCreateRequest(title="FIR/2026/001 — Dock Fraud", crime_type="fraud", city="Surat"),
        world["officer"],
        db,
    )
    cid = created["id"]
    assert created["workflow"]["stage"] == "intake"

    # Proposed task stays proposed until human accepts
    task = cases_router.create_case_task(
        cid, cases_router.CaseTaskCreateRequest(title="Verify bank ledger", status="proposed", source="detective_ai"),
        world["officer"],
        db,
    )
    assert task["status"] == "proposed"
    accepted = cases_router.update_case_task(cid, task["id"], cases_router.CaseTaskUpdateRequest(status="open"), world["officer"], db)
    assert accepted["status"] == "open"

    # Non-admin investigator cannot close a case (Gate 4 sovereignty)
    with pytest.raises(HTTPException) as exc:
        cases_router.update_case_stage(
            cid, cases_router.CaseStageUpdateRequest(stage="closed", force_close=True), world["officer"], db
        )
    assert exc.value.status_code == 403

    # Admin supervisor closes case cleanly
    closed_wf = cases_router.update_case_stage(
        cid,
        cases_router.CaseStageUpdateRequest(stage="closed", closure_notes="Verified & archived", force_close=True),
        world["admin"],
        db,
    )
    assert closed_wf["stage"] == "closed"
    assert closed_wf["approved_by"] == world["admin"].id


def test_phase3_discover_st_dbscan_spikes_root_subgraph_and_review_gate(db, world):
    # 3 proximate incidents in 2026-10 + 1 old 2020 incident at exact same spot
    for idx, dt in enumerate(["2026-10-01", "2026-10-10", "2026-10-18", "2020-02-01"]):
        db.add(
            Entity(
                entity_type="crime_event",
                name=f"Highway Theft #{idx}",
                agency_id=world["police"].id,
                is_shared=True,
                latitude=23.02 + idx * 0.002,
                longitude=72.57 + idx * 0.002,
                attributes={"crime_type": "highway_theft", "city": "Ahmedabad", "date": dt},
            )
        )
    db.flush()

    found = patterns_router.run_pattern_detection(world["officer"], db)
    st_hotspots = [p for p in found if p["pattern_type"] == "spatial_temporal_hotspot"]
    assert len(st_hotspots) == 1
    assert len(st_hotspots[0]["entity_ids"]) == 3  # 2020 incident excluded by temporal window!
    assert any(p["pattern_type"] == "emerging_risk_spike" for p in found)

    # Gate 3: Validate pattern creates a proposed CaseTask on Case Board
    target_pat = st_hotspots[0]
    reviewed = patterns_router.review_pattern(
        target_pat["id"], patterns_router.PatternReviewRequest(action="validate"), world["officer"], db
    )
    assert reviewed["status"] == "validated"
    assert reviewed["created_task_id"] is not None

    # Dismissing persists across re-scans
    mo_pat = next(p for p in found if p["pattern_type"] == "modus_operandi_cluster")
    patterns_router.review_pattern(
        mo_pat["id"], patterns_router.PatternReviewRequest(action="dismiss"), world["officer"], db
    )
    rescan = patterns_router.run_pattern_detection(world["officer"], db)
    assert all(p["id"] != mo_pat["id"] for p in rescan)

    # Root subgraph across 3 connected entities
    g = nx.Graph()
    g.add_node(1, name="C1")
    g.add_node(2, name="Broker")
    g.add_node(3, name="C2")
    g.add_node(4, name="C3")
    g.add_edges_from([(1, 2, {"rel_type": "linked"}), (2, 3, {"rel_type": "linked"}), (2, 4, {"rel_type": "linked"})])
    sub = analysis.root_subgraph(g, [1, 3, 4])
    assert sub["found"] is True
    assert sub["intermediary_ids"] == [2]


def test_phase4_detective_ai_scoped_offline_narrative_gaps_and_chat(db, world):
    case_ent = Entity(
        entity_type="crime_event",
        name="FIR/2026/050 — Financial Shell Case",
        agency_id=world["police"].id,
        is_shared=False,
        attributes={"crime_type": "fraud", "city": "Ahmedabad", "date": "2026-06-15"},
    )
    suspect = Entity(entity_type="person", name="Karan Desai", agency_id=world["police"].id, is_shared=False)
    hidden_telecom = Entity(entity_type="phone", name="+91 99999 12345", agency_id=world["telecom"].id, is_shared=False)
    db.add_all([case_ent, suspect, hidden_telecom])
    db.flush()

    db.add_all([
        Relationship(
            src_entity_id=suspect.id, dst_entity_id=case_ent.id, rel_type="suspect_in",
            confidence=0.9, valid_from=date(2026, 6, 15), agency_id=world["police"].id,
        ),
        Relationship(
            src_entity_id=suspect.id, dst_entity_id=hidden_telecom.id, rel_type="owns",
            confidence=0.95, valid_from=date(2026, 6, 10), agency_id=world["telecom"].id,
        ),
    ])
    db.flush()

    narr = cases_router.detective_reconstruct(case_ent.id, world["officer"], db)
    assert "Karan Desai" in narr["narrative"]
    # Strict zero-leak check: officer must NEVER see hidden_telecom
    assert "+91 99999 12345" not in narr["narrative"]
    assert all(c["id"] != hidden_telecom.id for c in narr["citations"])

    gap_res = cases_router.detective_analyze(case_ent.id, world["officer"], db)
    assert len(gap_res["gaps"]) >= 2  # Missing files + missing phone/vehicle in police scope
    assert len(gap_res["proposed_leads"]) >= 2
    assert all(l["status"] == "proposed" for l in gap_res["proposed_leads"])

    chat_res = cases_router.detective_chat(
        case_ent.id,
        cases_router.DetectiveChatRequest(question="What gaps exist for Karan Desai?", history=[]),
        world["officer"],
        db,
    )
    assert "Karan Desai" in chat_res["answer"]
    assert "+91 99999 12345" not in chat_res["answer"]
