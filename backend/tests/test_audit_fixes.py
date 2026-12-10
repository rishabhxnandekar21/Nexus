"""Regression tests for the fixes made during the December 2026 end-to-end audit.

Each test pins one bug that the audit's investigation simulation surfaced.
"""

from datetime import date

from app.graph import build_graph
from app.ingest import KNOWN_DOMAINS
from app.models import Agency, Entity, Relationship, User
from app.resolution import _exact_identifier_pairs, run_resolution
from app.routers.ingest import _confidence


def _world(db):
    bureau = Agency(name="Bureau", code="T_BUREAU")
    telecom = Agency(name="Telecom", code="T_TEL")
    db.add_all([bureau, telecom])
    db.flush()
    admin = User(username="t_admin", password_hash="x", role="admin", agency_id=bureau.id)
    db.add(admin)
    db.flush()
    return bureau, telecom, admin


def test_refuted_relationship_leaves_the_live_graph(db):
    """A link revised to confidence 0 stays in the table but not in the graph."""
    bureau, _, admin = _world(db)
    suspect = Entity(entity_type="person", name="Suspect", agency_id=bureau.id)
    case = Entity(entity_type="crime_event", name="Case", agency_id=bureau.id)
    db.add_all([suspect, case])
    db.flush()
    rel = Relationship(src_entity_id=suspect.id, dst_entity_id=case.id, rel_type="suspect_in",
                       confidence=0.6, valid_from=date(2026, 3, 14), agency_id=bureau.id)
    db.add(rel)
    db.flush()
    assert build_graph(db, admin).has_edge(suspect.id, case.id)

    rel.confidence = 0.0
    db.flush()
    assert not build_graph(db, admin).has_edge(suspect.id, case.id)
    assert db.get(Relationship, rel.id) is not None  # history kept


def test_cross_agency_duplicate_phone_is_proposed(db):
    """Same number from two agencies -> one exact-identifier candidate, not auto-merged."""
    bureau, telecom, _ = _world(db)
    a = Entity(entity_type="phone", name="+91 55509 00001", agency_id=bureau.id)
    b = Entity(entity_type="phone", name="55509-00001", agency_id=telecom.id)
    db.add_all([a, b])
    db.flush()
    assert _exact_identifier_pairs(db) == [(a.id, b.id, "5550900001")]
    out = run_resolution(db)
    assert out["candidates_created"] == 1
    assert db.get(Entity, b.id) is not None  # a human still has to confirm


def test_uncapped_graph_keeps_low_degree_nodes(db, monkeypatch):
    """Path/what-if graphs must not drop nodes to the drawing cap."""
    import app.graph as graph_module

    bureau, _, admin = _world(db)
    monkeypatch.setattr(graph_module, "NODE_CAP", 2)
    nodes = [Entity(entity_type="person", name=f"N{i}", agency_id=bureau.id) for i in range(4)]
    db.add_all(nodes)
    db.flush()
    assert build_graph(db, admin).number_of_nodes() == 2
    assert build_graph(db, admin, cap=False).number_of_nodes() == 4


def test_llm_confidence_words_do_not_500():
    assert _confidence("high") == 0.9
    assert _confidence("0.42") == 0.42
    assert _confidence(None) == 0.8
    assert _confidence(7) == 1.0


def test_known_domains_include_routing_domains():
    assert {"police_fir", "telecom_cdr", "witness_statement"} <= KNOWN_DOMAINS


# --------------------------------------------------------------------------
# Edge direction and parallel relationships (found late in the audit by
# audit-output/scripts/direction_check.py: 383 of 1,032 exported canvas edges
# and 48 of 71 LLM timeline events named the stored source and target the
# wrong way round, because nx.Graph is undirected).
# --------------------------------------------------------------------------


def test_exported_edge_keeps_stored_direction(db):
    """The canvas draws an arrowhead at `target`: it must be the stored dst, whatever the node order."""
    from app.analysis import root_subgraph
    from app.graph import to_cytoscape

    bureau, _, admin = _world(db)
    # two pairs, one recorded low-id -> high-id and one high-id -> low-id, so one
    # of them is reversed by NetworkX's insertion-ordered edge tuple
    low_a = Entity(entity_type="person", name="LowA", agency_id=bureau.id)
    high_a = Entity(entity_type="crime_event", name="HighA", agency_id=bureau.id)
    low_b = Entity(entity_type="crime_event", name="LowB", agency_id=bureau.id)
    high_b = Entity(entity_type="person", name="HighB", agency_id=bureau.id)
    db.add_all([low_a, high_a, low_b, high_b])
    db.flush()
    stored = {(low_a.id, high_a.id), (high_b.id, low_b.id)}
    for src, dst in stored:
        db.add(Relationship(src_entity_id=src, dst_entity_id=dst, rel_type="suspect_in",
                            confidence=0.7, valid_from=date(2026, 3, 14), agency_id=bureau.id))
    db.flush()

    graph = build_graph(db, admin)
    raw = {(u, v) for u, v in graph.edges()}
    assert raw != stored, "precondition: the undirected tuple is reversed for at least one pair"

    exported = {(int(e["data"]["source"]), int(e["data"]["target"])) for e in to_cytoscape(graph)["edges"]}
    assert exported == stored

    sub = root_subgraph(graph, [high_b.id, low_b.id])
    assert [(e["src"], e["dst"]) for e in sub["edges"]] == [(high_b.id, low_b.id)]


def test_parallel_relationships_keep_every_type_and_direction(db):
    """One graph edge per pair is still a simple graph, but the LLM context gets every relationship."""
    from app.detective import timeline_events_from_graph

    bureau, _, admin = _world(db)
    a = Entity(entity_type="person", name="Alpha", agency_id=bureau.id)
    b = Entity(entity_type="person", name="Beta", agency_id=bureau.id)
    db.add_all([a, b])
    db.flush()
    db.add_all([
        Relationship(src_entity_id=a.id, dst_entity_id=b.id, rel_type="family_of", confidence=0.9,
                     valid_from=date(2026, 1, 1), agency_id=bureau.id),
        Relationship(src_entity_id=b.id, dst_entity_id=a.id, rel_type="transacted_with", confidence=0.8,
                     valid_from=date(2026, 2, 1), source_case="BANK-1", agency_id=bureau.id),
    ])
    db.flush()

    graph = build_graph(db, admin)
    assert graph.number_of_edges() == 1
    events = timeline_events_from_graph(graph)
    assert [(e["src_id"], e["dst_id"], e["rel_type"]) for e in events] == [
        (a.id, b.id, "family_of"),
        (b.id, a.id, "transacted_with"),
    ]
    assert events[1]["source_case"] == "BANK-1" and events[1]["confidence"] == 0.8


def test_entity_brief_states_who_paid_whom(db):
    """The brief names subject and object from the stored direction, from either end of the link."""
    from app.routers.query import _facts

    bureau, _, admin = _world(db)
    payee = Entity(entity_type="person", name="Payee", agency_id=bureau.id)
    firm = Entity(entity_type="organization", name="Shell Firm", agency_id=bureau.id)
    db.add_all([payee, firm])
    db.flush()
    db.add(Relationship(src_entity_id=firm.id, dst_entity_id=payee.id, rel_type="transacted_with",
                        confidence=0.8, valid_from=date(2026, 3, 20), agency_id=bureau.id))
    db.flush()

    for subject in (payee, firm):
        assert "Shell Firm --transacted with--> Payee" in _facts(db, admin, subject)
