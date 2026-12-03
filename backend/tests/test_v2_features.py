"""Tests for Nexus v2.0 features: Merkle batching, ingestion staging, DBSCAN patterns, and link probability."""

from datetime import date

import networkx as nx
from sqlalchemy import select

from app import analysis, blockchain, ingest, patterns
from app.audit import verify_chain, write_audit
from app.models import Agency, Entity, User


def test_multi_leaf_merkle_tree_and_batch_audit(db):
    agency = db.scalar(select(Agency).limit(1))
    user = db.scalar(select(User).limit(1))
    if agency is None or user is None:
        return

    rows = [write_audit(db, user, f"batch_op_{i}", "entity", str(i)) for i in range(5)]
    db.flush()

    roots = {r.merkle_root for r in rows}
    assert len(roots) == 1  # All 5 rows share one batched Merkle root
    for r in rows:
        assert blockchain.verify_merkle_proof(r.hash, r.merkle_proof, r.merkle_root)

    assert verify_chain(db) == {"valid": True, "broken_at_seq": None, "checked": 5}


def test_ingest_parse_extract_and_authenticity_flags(db):
    agency = db.scalar(select(Agency).limit(1))
    user = db.scalar(select(User).limit(1))
    if agency is None or user is None:
        return

    existing = Entity(
        entity_type="person",
        name="Ramesh Patel",
        agency_id=agency.id,
        is_shared=True,
    )
    db.add(existing)
    db.flush()

    raw = b"FIR/2024/0881: Ramesh Patel called +91 98250 11223 in Ahmedabad on 2024-05-01."
    fmt, text, rows = ingest.parse_file("fir_report.txt", raw)
    assert fmt == "txt"
    domain, extracted = ingest.classify_and_extract("fir_report.txt", text, rows)
    assert domain == "police_fir"

    score, flags, links = ingest.analyze_authenticity_and_links(db, user, extracted, text, None)
    assert 0.0 < score <= 1.0
    assert any(lk["existing_entity_id"] == existing.id for lk in links)
    assert any("Common link found" in f["message"] for f in flags)


def test_dbscan_pattern_detection(db):
    agency = db.scalar(select(Agency).limit(1))
    user = db.scalar(select(User).limit(1))
    if agency is None or user is None:
        return

    for i in range(4):
        db.add(
            Entity(
                entity_type="crime_event",
                name=f"Highway Accident #{i}",
                agency_id=agency.id,
                is_shared=True,
                latitude=23.02 + i * 0.005,
                longitude=72.57 + i * 0.005,
                attributes={"crime_type": "accident", "city": "Ahmedabad"},
            )
        )
    db.flush()

    found = patterns.detect_and_store_patterns(db, user)
    assert any("Hotspot" in p["title"] or "accident" in p["title"] for p in found)


def test_common_links_and_connect_probability():
    g = nx.Graph()
    g.add_node(1, name="Case A", entity_type="crime_event", latitude=23.02, longitude=72.57, attributes={"crime_type": "theft"})
    g.add_node(2, name="Case B", entity_type="crime_event", latitude=23.03, longitude=72.58, attributes={"crime_type": "theft"})
    g.add_node(3, name="Broker X", entity_type="person", attributes={})
    g.add_edge(1, 3)
    g.add_edge(2, 3)

    res = analysis.connect_probability(g, 1, 2)
    assert res["probability"] > 0.4
    assert res["common"]["found"] is True
    assert res["common"]["shared_neighbours"][0]["entity_id"] == 3
