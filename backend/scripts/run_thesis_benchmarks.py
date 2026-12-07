"""Reproducible thesis & research paper benchmark suite (Experiments 1-4).

Runs inside a rolled-back database transaction so live development data is never altered.
Outputs metrics to stdout and `backend/data/thesis_benchmarks.json`.

Usage:
    python scripts/run_thesis_benchmarks.py
"""

from __future__ import annotations

import json
import sys
import time
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import networkx as nx
from fastapi import HTTPException
from sqlalchemy import delete, update
from sqlalchemy.orm import Session

from app import analysis, blockchain, detective, patterns
from app.audit import verify_chain, write_audit
from app.database import engine, ensure_schema
from app.graph import build_graph
from app.models import (
    Agency,
    AuditLog,
    CaseFile,
    CaseNote,
    CaseTask,
    CaseWorkflow,
    DetectedPattern,
    Entity,
    IngestJob,
    Relationship,
    ResolutionCandidate,
    User,
)
from app.routers import entities as entities_router

OUT_PATH = Path(__file__).resolve().parents[1] / "data" / "thesis_benchmarks.json"


def run_all() -> dict:
    ensure_schema()
    connection = engine.connect()
    outer_tx = connection.begin()
    db = Session(bind=connection)
    db.commit = db.flush  # keep all writes inside rolled-back benchmark transaction

    try:
        for tbl in (
            ResolutionCandidate,
            Relationship,
            CaseTask,
            CaseNote,
            CaseWorkflow,
            CaseFile,
            IngestJob,
            DetectedPattern,
            Entity,
            AuditLog,
        ):
            db.execute(delete(tbl))
        db.flush()

        # Setup 3 agencies + users
        agencies = {}
        for code, name in [
            ("CENTRAL_BUREAU", "Central Investigation Bureau"),
            ("TELECOM", "Telecom Bureau"),
            ("RTO", "Regional Transport Office"),
        ]:
            ag = db.query(Agency).filter_by(code=code).first()
            if ag is None:
                ag = Agency(code=code, name=name)
                db.add(ag)
                db.flush()
            agencies[code] = ag

        users = {}
        for uname, role, code in [
            ("bench_admin", "admin", "CENTRAL_BUREAU"),
            ("bench_police", "investigator", "CENTRAL_BUREAU"),
            ("bench_telecom", "investigator", "TELECOM"),
            ("bench_rto", "investigator", "RTO"),
        ]:
            u = User(username=uname, password_hash="x", role=role, agency_id=agencies[code].id)
            db.add(u)
            db.flush()
            users[uname] = u

        # ------------------------------------------------------------------
        # Experiment 1: Agency Access & Zero-Leak Boundary
        # ------------------------------------------------------------------
        e_pol = Entity(entity_type="person", name="Suspect Alpha", agency_id=agencies["CENTRAL_BUREAU"].id, is_shared=False)
        e_pol_sh = Entity(entity_type="crime_event", name="FIR/2026/B1", agency_id=agencies["CENTRAL_BUREAU"].id, is_shared=True, latitude=23.02, longitude=72.57, attributes={"crime_type": "fraud", "city": "Ahmedabad", "date": "2026-08-01"})
        e_tel = Entity(entity_type="phone", name="+91 98000 11111", agency_id=agencies["TELECOM"].id, is_shared=True)
        e_tel_priv = Entity(entity_type="phone", name="+91 98000 22222", agency_id=agencies["TELECOM"].id, is_shared=False)
        e_rto = Entity(entity_type="vehicle", name="GJ-01-XX-9999", agency_id=agencies["RTO"].id, is_shared=False)
        db.add_all([e_pol, e_pol_sh, e_tel, e_tel_priv, e_rto])
        db.flush()

        db.add_all([
            Relationship(src_entity_id=e_pol.id, dst_entity_id=e_pol_sh.id, rel_type="suspect_in", valid_from=date(2026, 8, 1), agency_id=agencies["CENTRAL_BUREAU"].id),
            Relationship(src_entity_id=e_pol.id, dst_entity_id=e_tel.id, rel_type="owns", valid_from=date(2026, 8, 1), agency_id=agencies["TELECOM"].id),
            Relationship(src_entity_id=e_tel.id, dst_entity_id=e_tel_priv.id, rel_type="called", valid_from=date(2026, 8, 1), agency_id=agencies["TELECOM"].id),
            Relationship(src_entity_id=e_pol.id, dst_entity_id=e_rto.id, rel_type="owns", valid_from=date(2026, 8, 1), agency_id=agencies["RTO"].id),
        ])
        db.flush()

        exp1 = {}
        for uname, u in users.items():
            g = build_graph(db, u)
            exp1[uname] = {"nodes": g.number_of_nodes(), "edges": g.number_of_edges()}

        # Probe private entities from unauthorized investigators
        probes = [(users["bench_police"], e_tel_priv.id), (users["bench_police"], e_rto.id), (users["bench_telecom"], e_pol.id), (users["bench_rto"], e_tel_priv.id)]
        blocked_404 = 0
        for u, eid in probes:
            try:
                entities_router.get_entity(eid, u, db)
            except HTTPException as exc:
                if exc.status_code == 404:
                    blocked_404 += 1
        exp1["cross_agency_probe_404_rate"] = round(blocked_404 / len(probes), 3)

        # ------------------------------------------------------------------
        # Experiment 2: Audit & Merkle Batching Benchmark + Tamper Detection
        # ------------------------------------------------------------------
        t0 = time.perf_counter()
        rows = [write_audit(db, users["bench_admin"], f"bench_op_{i}", "entity", str(i)) for i in range(10)]
        audit_ms = round((time.perf_counter() - t0) * 1000, 2)

        # Compare single-leaf vs 5-leaf Merkle root anchoring calls
        t1 = time.perf_counter()
        single_roots = [blockchain.build_merkle_tree([r.hash])[0] for r in rows]
        single_ms = round((time.perf_counter() - t1) * 1000, 4)

        t2 = time.perf_counter()
        batch_roots = [blockchain.build_merkle_tree([r.hash for r in rows[i : i + 5]])[0] for i in (0, 5)]
        batch_ms = round((time.perf_counter() - t2) * 1000, 4)

        pre_tamper = verify_chain(db)
        db.execute(update(AuditLog).where(AuditLog.seq == 4).values(details={"tampered": True}))
        db.expire_all()
        post_tamper = verify_chain(db)

        exp2 = {
            "rows_written": len(rows),
            "write_10_audit_rows_ms": audit_ms,
            "single_row_anchor_txs": len(single_roots),
            "batched_5row_anchor_txs": len(batch_roots),
            "on_chain_tx_reduction_pct": round((1 - len(batch_roots) / len(single_roots)) * 100, 1),
            "merkle_single_tree_ms": single_ms,
            "merkle_batch_tree_ms": batch_ms,
            "pre_tamper_valid": pre_tamper["valid"],
            "tamper_detected": not post_tamper["valid"],
            "detected_broken_seq": post_tamper["broken_at_seq"],
        }

        # ------------------------------------------------------------------
        # Experiment 3: Discover AI Ablations (ST-DBSCAN vs Spatial; Link Prob)
        # ------------------------------------------------------------------
        st_incidents = []
        # 4 incidents in Oct 2026 + 3 incidents in Jan 2020 at the same Ahmedabad spot
        for idx, dt in enumerate(["2026-10-01", "2026-10-05", "2026-10-09", "2026-10-12", "2020-01-03", "2020-01-10", "2020-01-15"]):
            ent = Entity(
                entity_type="crime_event",
                name=f"Ablation Incident {idx}",
                agency_id=agencies["CENTRAL_BUREAU"].id,
                is_shared=True,
                latitude=23.03 + idx * 0.001,
                longitude=72.58 + idx * 0.001,
                attributes={"crime_type": "cargo_theft", "city": "Ahmedabad", "date": dt},
            )
            db.add(ent)
            db.flush()
            st_incidents.append((ent, (ent.latitude, ent.longitude), date.fromisoformat(dt)))

        spatial_clusters = patterns.detect_spatial_only_clusters([(e, c) for e, c, _ in st_incidents])
        st_clusters = patterns.detect_spatiotemporal_clusters(st_incidents)

        # Link discovery ablation on held-out graph
        lg = nx.Graph()
        lg.add_node(1, name="Case A", entity_type="crime_event", latitude=23.02, longitude=72.57, attributes={"crime_type": "theft", "date": "2026-10-01", "city": "Ahmedabad"})
        lg.add_node(2, name="Case B", entity_type="crime_event", latitude=23.025, longitude=72.575, attributes={"crime_type": "theft", "date": "2026-10-06", "city": "Ahmedabad"})
        lg.add_node(3, name="Case C", entity_type="crime_event", latitude=19.07, longitude=72.87, attributes={"crime_type": "cyber", "date": "2021-01-01", "city": "Mumbai"})
        lg.add_node(4, name="Shared Vehicle", entity_type="vehicle", attributes={})
        lg.add_edge(1, 4, valid_from=date(2026, 10, 1))
        lg.add_edge(2, 4, valid_from=date(2026, 10, 6))

        aa_only = next((s for _, _, s in nx.adamic_adar_index(lg, [(1, 2)])), 0.0)
        ms_true = analysis.connect_probability(lg, 1, 2)["probability"]
        ms_neg = analysis.connect_probability(lg, 1, 3)["probability"]

        exp3 = {
            "spatial_only_clusters": len(spatial_clusters),
            "spatial_only_max_cluster_size": len(spatial_clusters[0]) if spatial_clusters else 0,
            "st_dbscan_clusters": len(st_clusters),
            "cross_era_false_merge_eliminated": len(st_clusters) == 2 and len(spatial_clusters) == 1,
            "adamic_adar_pos_pair": round(aa_only, 4),
            "multi_signal_prob_pos_pair": ms_true,
            "multi_signal_prob_neg_pair": ms_neg,
            "probability_separation_margin": round(ms_true - ms_neg, 3),
        }

        # ------------------------------------------------------------------
        # Experiment 4: Detective AI Grounding & Human Gate Latency
        # ------------------------------------------------------------------
        t_det = time.perf_counter()
        narr = detective.reconstruct_narrative(db, users["bench_police"], e_pol_sh.id)
        gaps = detective.analyze_gaps_and_leads(db, users["bench_police"], e_pol_sh.id)
        det_ms = round((time.perf_counter() - t_det) * 1000, 2)

        scoped_ids = set(build_graph(db, users["bench_police"]).nodes)
        cited_ids = {c["id"] for c in narr["citations"]}
        grounded_rate = round(len(cited_ids & scoped_ids) / len(cited_ids), 3) if cited_ids else 1.0

        exp4 = {
            "detective_mode": narr["mode"],
            "detective_latency_ms": det_ms,
            "citations_count": len(cited_ids),
            "citation_grounding_rate": grounded_rate,
            "cross_agency_leaks": len(cited_ids - scoped_ids),
            "gaps_detected": len(gaps["gaps"]),
            "proposed_leads_requiring_human_gate": len(gaps["proposed_leads"]),
        }

        report = {
            "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "experiment_1_agency_zero_leak": exp1,
            "experiment_2_audit_merkle_evm": exp2,
            "experiment_3_discover_ai_ablations": exp3,
            "experiment_4_detective_ai_sovereignty": exp4,
        }
        OUT_PATH.write_text(json.dumps(report, indent=2), encoding="utf-8")
        print(json.dumps(report, indent=2))
        return report
    finally:
        db.close()
        outer_tx.rollback()
        connection.close()


if __name__ == "__main__":
    run_all()
