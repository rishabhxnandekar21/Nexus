"""Network impact simulation and link prediction. F9.

Two deliberately narrow claims, and the naming matters. This removes nodes from
a graph of records that already exist and measures how the structure changes,
and it ranks pairs that are structurally likely to be connected but are not
recorded as connected. It does not predict crime, and it does not predict that
any person will offend - see PRD Section 4, N1. The UI says "network impact
simulation" for the same reason.

Consumes the graph `graph.py` returns and never edits it, which is the one
interface between the two of us (PRD Section 11).
"""

from __future__ import annotations

import math
from datetime import date

import networkx as nx

TOP_RISERS = 5


def _component_stats(graph: nx.Graph) -> dict:
    components = list(nx.connected_components(graph)) if graph.number_of_nodes() else []
    return {
        "node_count": graph.number_of_nodes(),
        "edge_count": graph.number_of_edges(),
        "component_count": len(components),
        "largest_component_size": max((len(c) for c in components), default=0),
    }


def _betweenness(graph: nx.Graph) -> dict[int, float]:
    """Exact betweenness. Cheap enough at the PRD's 1,500-entity ceiling.

    Sampling with k would make the before/after comparison noisy, and a node
    appearing to rise because of sampling error would be worse than useless on a
    screen that is meant to say who the new key connector is.
    """
    if graph.number_of_nodes() < 3:
        return dict.fromkeys(graph.nodes, 0.0)
    return nx.betweenness_centrality(graph, normalized=True)


def what_if(graph: nx.Graph, remove_entity_ids: list[int]) -> dict:
    """Remove nodes and report how the network's shape changed.

    `top_risers` is the five nodes whose betweenness rose most - in plain terms,
    who has to be routed through now that the removed nodes are gone. Nodes that
    were removed are excluded, and so are nodes whose betweenness did not move,
    because a list padded with zeros reads as a result when it is not.
    """
    present = [i for i in remove_entity_ids if graph.has_node(i)]

    before_stats = _component_stats(graph)
    before_bc = _betweenness(graph)

    reduced = graph.copy()
    reduced.remove_nodes_from(present)

    after_stats = _component_stats(reduced)
    after_bc = _betweenness(reduced)

    removed = set(present)
    shifts = []
    for node in reduced.nodes:
        if node in removed:
            continue
        before = before_bc.get(node, 0.0)
        after = after_bc.get(node, 0.0)
        delta = after - before
        if delta <= 0:
            continue
        shifts.append({
            "entity_id": node,
            "name": reduced.nodes[node].get("name", str(node)),
            "before": round(before, 6),
            "after": round(after, 6),
            "delta": round(delta, 6),
        })
    shifts.sort(key=lambda s: s["delta"], reverse=True)

    return {
        "removed_entity_ids": present,
        "before": before_stats,
        "after": after_stats,
        "top_risers": shifts[:TOP_RISERS],
    }


def predict_links(graph: nx.Graph, entity_id: int, k: int = 5) -> list[dict]:
    """Likely-but-absent links for one entity, ranked by Adamic-Adar.

    Both measures come from NetworkX. Adamic-Adar weights a shared neighbour by
    the inverse log of its degree, so two people who share a quiet contact score
    higher than two who share a hub everyone touches - which is the more
    interesting signal. Jaccard is reported alongside it as the plainer
    "how much of your world overlaps" number.

    Only non-adjacent pairs with at least one neighbour in common are considered;
    everything else scores zero and would just pad the list.
    """
    if not graph.has_node(entity_id):
        return []

    mine = set(graph.neighbors(entity_id))
    candidates = [
        other for other in graph.nodes
        if other != entity_id
        and not graph.has_edge(entity_id, other)
        and mine & set(graph.neighbors(other))
    ]
    if not candidates:
        return []

    pairs = [(entity_id, other) for other in candidates]
    # A common neighbour has degree >= 2 by definition, so log(degree) is never
    # zero and NetworkX's Adamic-Adar cannot divide by zero here.
    adamic = {v: score for _, v, score in nx.adamic_adar_index(graph, pairs)}
    jaccard = {v: score for _, v, score in nx.jaccard_coefficient(graph, pairs)}

    out = []
    for other in candidates:
        shared = sorted(mine & set(graph.neighbors(other)))
        out.append({
            "source_entity_id": entity_id,
            "target_entity_id": other,
            "target_name": graph.nodes[other].get("name", str(other)),
            "adamic_adar": round(adamic.get(other, 0.0), 4),
            "jaccard": round(jaccard.get(other, 0.0), 4),
            "shared_neighbour_ids": shared,
            "shared_neighbour_names": [
                graph.nodes[s].get("name", str(s)) for s in shared
            ],
        })

    out.sort(key=lambda p: (p["adamic_adar"], p["jaccard"]), reverse=True)
    return out[:k]


def _haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.atan2(math.sqrt(a), math.sqrt(1 - a))


def common_links(graph: nx.Graph, a_id: int, b_id: int) -> dict:
    """Find shared direct/2-hop intermediaries and shortest path between two entities."""
    if not graph.has_node(a_id) or not graph.has_node(b_id):
        return {"found": False, "shared_neighbours": [], "shortest_path": [], "path_names": []}

    a_nb = set(graph.neighbors(a_id))
    b_nb = set(graph.neighbors(b_id))
    shared_1hop = sorted(a_nb & b_nb)

    try:
        sp = nx.shortest_path(graph, a_id, b_id)
    except nx.NetworkXNoPath:
        sp = []

    return {
        "found": bool(shared_1hop or sp),
        "shared_neighbours": [
            {
                "entity_id": nid,
                "name": graph.nodes[nid].get("name", str(nid)),
                "entity_type": graph.nodes[nid].get("entity_type", "unknown"),
            }
            for nid in shared_1hop
        ],
        "shortest_path": sp,
        "path_names": [graph.nodes[n].get("name", str(n)) for n in sp],
    }


def _parse_node_date(graph: nx.Graph, node_id: int) -> date | None:
    attrs = (graph.nodes[node_id].get("attributes") or {}) if graph.has_node(node_id) else {}
    raw = str(attrs.get("date") or "").strip()[:10]
    if raw:
        try:
            return date.fromisoformat(raw)
        except ValueError:
            pass
    dates = []
    for nb in graph.neighbors(node_id):
        vf = graph.edges[node_id, nb].get("valid_from")
        if isinstance(vf, date):
            dates.append(vf)
        elif isinstance(vf, str):
            try:
                dates.append(date.fromisoformat(vf[:10]))
            except ValueError:
                pass
    return min(dates) if dates else None


def _text_similarity(text_a: str, text_b: str) -> float:
    if not text_a.strip() or not text_b.strip():
        return 0.0
    try:
        from sklearn.feature_extraction.text import TfidfVectorizer
        from sklearn.metrics.pairwise import cosine_similarity

        mat = TfidfVectorizer(stop_words="english").fit_transform([text_a, text_b])
        return float(cosine_similarity(mat[0:1], mat[1:2])[0, 0])
    except Exception:
        ta = {w for w in text_a.lower().split() if len(w) > 2}
        tb = {w for w in text_b.lower().split() if len(w) > 2}
        return (len(ta & tb) / len(ta | tb)) if (ta and tb) else 0.0


def connect_probability(
    graph: nx.Graph,
    a_id: int,
    b_id: int,
    text_map: dict[int, str] | None = None,
) -> dict:
    """Compute calibrated probability (0-1) that two incidents or entities are connected."""
    if not graph.has_node(a_id) or not graph.has_node(b_id):
        return {"probability": 0.0, "factors": [], "common": common_links(graph, a_id, b_id)}

    common = common_links(graph, a_id, b_id)
    factors: list[dict] = []
    score = 0.0

    # 1. Direct edge
    if graph.has_edge(a_id, b_id):
        score += 0.90
        factors.append({"signal": "direct_link", "contribution": 0.90, "detail": "Directly linked in records"})
    else:
        # 2. Shared neighbours (Adamic-Adar)
        aa = next((s for _, _, s in nx.adamic_adar_index(graph, [(a_id, b_id)])), 0.0)
        aa_contrib = min(0.40, aa * 0.18)
        if aa_contrib > 0:
            score += aa_contrib
            factors.append({
                "signal": "shared_intermediaries",
                "contribution": round(aa_contrib, 3),
                "detail": f"{len(common['shared_neighbours'])} shared neighbour(s) (Adamic-Adar {aa:.2f})",
            })

        # 3. Shortest path proximity
        sp_len = len(common["shortest_path"]) - 1 if common["shortest_path"] else 0
        if 2 <= sp_len <= 4:
            sp_contrib = 0.25 / (sp_len - 1)
            score += sp_contrib
            factors.append({
                "signal": "network_proximity",
                "contribution": round(sp_contrib, 3),
                "detail": f"Connected in {sp_len} hops",
            })

    # 4. Spatial proximity
    na, nb = graph.nodes[a_id], graph.nodes[b_id]
    if na.get("latitude") is not None and nb.get("latitude") is not None:
        dist = _haversine_km(na["latitude"], na["longitude"], nb["latitude"], nb["longitude"])
        if dist <= 15.0:
            sp_geo = 0.20 * max(0.0, 1.0 - dist / 15.0)
            score += sp_geo
            factors.append({
                "signal": "spatial_proximity",
                "contribution": round(sp_geo, 3),
                "detail": f"{dist:.1f} km apart",
            })

    # 5. Temporal proximity (<= 30 days)
    da, db_date = _parse_node_date(graph, a_id), _parse_node_date(graph, b_id)
    if da is not None and db_date is not None:
        days = abs((da - db_date).days)
        if days <= 30:
            t_contrib = 0.15 * max(0.0, 1.0 - days / 30.0)
            score += t_contrib
            factors.append({
                "signal": "temporal_proximity",
                "contribution": round(t_contrib, 3),
                "detail": f"{days} day(s) apart",
            })

    # 6. Attribute / MO similarity + TF-IDF text similarity
    aa_attr, ab_attr = na.get("attributes") or {}, nb.get("attributes") or {}
    if aa_attr.get("crime_type") and aa_attr.get("crime_type") == ab_attr.get("crime_type"):
        score += 0.15
        factors.append({
            "signal": "modus_operandi",
            "contribution": 0.15,
            "detail": f"Same incident type: {aa_attr.get('crime_type')}",
        })

    txt_a = (text_map or {}).get(a_id) or f"{na.get('name', '')} {' '.join(f'{k} {v}' for k, v in aa_attr.items())}"
    txt_b = (text_map or {}).get(b_id) or f"{nb.get('name', '')} {' '.join(f'{k} {v}' for k, v in ab_attr.items())}"
    sim = _text_similarity(txt_a, txt_b)
    if sim >= 0.15:
        txt_contrib = min(0.15, sim * 0.20)
        score += txt_contrib
        factors.append({
            "signal": "tfidf_mo_similarity",
            "contribution": round(txt_contrib, 3),
            "detail": f"TF-IDF narrative/attribute similarity ({sim:.2f})",
        })

    prob = round(min(0.99, max(0.02, score)), 3)
    return {"probability": prob, "factors": factors, "common": common}


def _directed_edge(graph: nx.Graph, u: int, v: int) -> dict:
    """One graph edge as {src, dst, ...} in the direction it was recorded in.

    keep_edges holds (min, max) id pairs, which say nothing about direction; the
    stored src/dst live on the edge itself (see build_graph).
    """
    attrs = graph.edges[u, v]
    src, dst = attrs.get("src_id", u), attrs.get("dst_id", v)
    return {
        "src": src,
        "dst": dst,
        "src_name": graph.nodes[src].get("name", str(src)),
        "dst_name": graph.nodes[dst].get("name", str(dst)),
        "rel_type": attrs.get("rel_type", ""),
    }


def root_subgraph(graph: nx.Graph, entity_ids: list[int]) -> dict:
    """Minimal connecting subgraph (Steiner-tree / path union) across 2-5 entities."""
    targets = [eid for eid in dict.fromkeys(entity_ids) if graph.has_node(eid)]
    if len(targets) < 2:
        return {"found": False, "target_ids": targets, "intermediary_ids": [], "node_ids": targets, "edges": []}

    keep_nodes: set[int] = set(targets)
    keep_edges: set[tuple[int, int]] = set()

    for i, src in enumerate(targets):
        for dst in targets[i + 1 :]:
            try:
                path = nx.shortest_path(graph, src, dst)
                keep_nodes.update(path)
                for u, v in zip(path, path[1:]):
                    keep_edges.add((min(u, v), max(u, v)))
            except nx.NetworkXNoPath:
                continue

    intermediaries = sorted(keep_nodes - set(targets))
    return {
        "found": len(keep_edges) > 0,
        "target_ids": targets,
        "intermediary_ids": intermediaries,
        "intermediary_names": [graph.nodes[n].get("name", str(n)) for n in intermediaries],
        "node_ids": sorted(keep_nodes),
        "node_names": [graph.nodes[n].get("name", str(n)) for n in sorted(keep_nodes)],
        "edges": [_directed_edge(graph, u, v) for u, v in sorted(keep_edges)],
    }
