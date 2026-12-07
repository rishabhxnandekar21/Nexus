"""Discover AI: Spatio-temporal pattern recognition, trend spikes, and cross-case signals (F7)."""

from __future__ import annotations

import hashlib
import math
from collections import defaultdict
from datetime import date

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.analysis import _haversine_km
from app.graph import entity_scope, relationship_scope
from app.models import DetectedPattern, Entity, Relationship, User
from app.routers.map import resolve_coords

ST_WINDOW_DAYS = 45
ST_RADIUS_KM = 10.0


def _pattern_key(pattern_type: str, discriminator: str) -> str:
    digest = hashlib.sha1(discriminator.encode("utf-8")).hexdigest()[:12]
    return f"{pattern_type}:{digest}"[:160]


def _incident_dates(db: Session, user: User, incident_ids: list[int]) -> dict[int, date]:
    """Resolve best-known occurrence date per incident from attributes or earliest edge."""
    if not incident_ids:
        return {}
    stmt = select(Relationship).where(
        or_(
            Relationship.src_entity_id.in_(incident_ids),
            Relationship.dst_entity_id.in_(incident_ids),
        )
    )
    r_scope = relationship_scope(user)
    if r_scope is not None:
        stmt = stmt.where(r_scope)

    earliest: dict[int, date] = {}
    for rel in db.scalars(stmt).all():
        for eid in (rel.src_entity_id, rel.dst_entity_id):
            if eid in incident_ids and (eid not in earliest or rel.valid_from < earliest[eid]):
                earliest[eid] = rel.valid_from
    return earliest


def _resolve_date(inc: Entity, rel_dates: dict[int, date]) -> date:
    attrs = inc.attributes or {}
    raw = str(attrs.get("date") or "").strip()[:10]
    if raw:
        try:
            return date.fromisoformat(raw)
        except ValueError:
            pass
    if inc.id in rel_dates:
        return rel_dates[inc.id]
    return inc.created_at.date() if inc.created_at else date.today()


def _serialize_pattern(row: DetectedPattern) -> dict:
    return {
        "id": row.id,
        "pattern_type": row.pattern_type,
        "pattern_key": row.pattern_key,
        "title": row.title,
        "description": row.description,
        "confidence": row.confidence,
        "entity_ids": row.entity_ids,
        "centroid_lat": row.centroid_lat,
        "centroid_lng": row.centroid_lng,
        "status": row.status,
        "detected_at": row.detected_at.isoformat() if row.detected_at else None,
    }


def detect_spatial_only_clusters(
    incidents_with_coords: list[tuple[Entity, tuple[float, float]]],
    radius_km: float = ST_RADIUS_KM,
    min_samples: int = 3,
) -> list[list[tuple[Entity, tuple[float, float]]]]:
    """Baseline spatial-only DBSCAN clustering (useful for ablation comparisons)."""
    if len(incidents_with_coords) < min_samples:
        return []
    try:
        import numpy as np
        from sklearn.cluster import DBSCAN

        coords_rad = np.radians([[c[0], c[1]] for _, c in incidents_with_coords])
        labels = DBSCAN(eps=radius_km / 6371.0, min_samples=min_samples, metric="haversine").fit_predict(coords_rad)
        groups: dict[int, list[tuple[Entity, tuple[float, float]]]] = defaultdict(list)
        for item, lbl in zip(incidents_with_coords, labels):
            if lbl != -1:
                groups[int(lbl)].append(item)
        return sorted(groups.values(), key=len, reverse=True)
    except Exception:
        return []


def detect_spatiotemporal_clusters(
    incidents: list[tuple[Entity, tuple[float, float], date]],
    radius_km: float = ST_RADIUS_KM,
    window_days: int = ST_WINDOW_DAYS,
    min_samples: int = 3,
) -> list[list[tuple[Entity, tuple[float, float], date]]]:
    """ST-DBSCAN: density-based clustering requiring BOTH <= radius_km and <= window_days."""
    n = len(incidents)
    if n < min_samples:
        return []

    adj: dict[int, list[int]] = {i: [] for i in range(n)}
    for i in range(n):
        _, (lat1, lng1), d1 = incidents[i]
        for j in range(i + 1, n):
            _, (lat2, lng2), d2 = incidents[j]
            if abs((d1 - d2).days) <= window_days and _haversine_km(lat1, lng1, lat2, lng2) <= radius_km:
                adj[i].append(j)
                adj[j].append(i)

    # Core points have >= min_samples - 1 neighbors inside the ST neighborhood
    core = {i for i in range(n) if len(adj[i]) >= min_samples - 1}
    visited: set[int] = set()
    clusters: list[list[tuple[Entity, tuple[float, float], date]]] = []

    for start in sorted(core):
        if start in visited:
            continue
        comp: set[int] = set()
        stack = [start]
        while stack:
            curr = stack.pop()
            if curr in comp:
                continue
            comp.add(curr)
            visited.add(curr)
            if curr in core:
                for nb in adj[curr]:
                    if nb not in comp:
                        stack.append(nb)
        if len(comp) >= min_samples:
            clusters.append([incidents[idx] for idx in sorted(comp)])

    clusters.sort(key=len, reverse=True)
    return clusters


def compute_monthly_trends(db: Session, user: User) -> dict:
    """Monthly incident counts + crime_type breakdown for Discover AI trend charts."""
    stmt = select(Entity).where(Entity.entity_type == "crime_event", Entity.is_deleted.is_(False))
    scope = entity_scope(user)
    if scope is not None:
        stmt = stmt.where(scope)
    incidents = list(db.scalars(stmt).all())
    rel_dates = _incident_dates(db, user, [e.id for e in incidents])

    by_month: dict[str, int] = defaultdict(int)
    by_type: dict[str, int] = defaultdict(int)
    for inc in incidents:
        d = _resolve_date(inc, rel_dates)
        by_month[d.strftime("%Y-%m")] += 1
        ctype = str((inc.attributes or {}).get("crime_type") or "incident")
        by_type[ctype] += 1

    return {
        "total_incidents": len(incidents),
        "by_month": [{"month": m, "count": c} for m, c in sorted(by_month.items())],
        "by_type": [{"crime_type": t, "count": c} for t, c in sorted(by_type.items(), key=lambda kv: kv[1], reverse=True)],
    }


def detect_and_store_patterns(db: Session, user: User) -> list[dict]:
    """Detect ST-DBSCAN hotspots, MO clusters, trend spikes, and cross-case bridges."""
    stmt = select(Entity).where(Entity.entity_type == "crime_event", Entity.is_deleted.is_(False))
    scope = entity_scope(user)
    if scope is not None:
        stmt = stmt.where(scope)
    incidents = list(db.scalars(stmt).all())
    if not incidents:
        return []

    rel_dates = _incident_dates(db, user, [e.id for e in incidents])
    inc_dates = {e.id: _resolve_date(e, rel_dates) for e in incidents}
    candidates: list[dict] = []

    # 1. Signature / Modus Operandi clustering by (crime_type, city)
    by_sig: dict[tuple[str, str], list[Entity]] = defaultdict(list)
    for inc in incidents:
        attrs = inc.attributes or {}
        ctype = str(attrs.get("crime_type") or "incident")
        city = str(attrs.get("city") or attrs.get("district") or "unknown")
        by_sig[(ctype, city)].append(inc)

    for (ctype, city), group in sorted(by_sig.items(), key=lambda kv: len(kv[1]), reverse=True):
        if len(group) < 2:
            continue
        coords = [c for c in (resolve_coords(e) for e in group) if c is not None]
        clat = sum(c[0] for c in coords) / len(coords) if coords else None
        clng = sum(c[1] for c in coords) / len(coords) if coords else None
        candidates.append(
            {
                "pattern_type": "modus_operandi_cluster",
                "pattern_key": _pattern_key("mo", f"{ctype}|{city}"),
                "title": f"{len(group)}x {ctype.replace('_', ' ')} in {city}",
                "description": f"Recurring {ctype.replace('_', ' ')} signature across {len(group)} recorded incidents in {city}.",
                "confidence": round(min(0.95, 0.55 + 0.08 * len(group)), 2),
                "entity_ids": [e.id for e in group],
                "centroid_lat": clat,
                "centroid_lng": clng,
            }
        )

    # 2. Spatio-Temporal ST-DBSCAN Hotspots (<= 10 km AND <= 45 days)
    mapped_st = []
    for e in incidents:
        c = resolve_coords(e)
        if c is not None:
            mapped_st.append((e, c, inc_dates[e.id]))

    for cluster in detect_spatiotemporal_clusters(mapped_st):
        clat = sum(c[0] for _, c, _ in cluster) / len(cluster)
        clng = sum(c[1] for _, c, _ in cluster) / len(cluster)
        dates = sorted(d for _, _, d in cluster)
        ids = sorted(ent.id for ent, _, _ in cluster)
        candidates.append(
            {
                "pattern_type": "spatial_temporal_hotspot",
                "pattern_key": _pattern_key("st", f"{clat:.2f}|{clng:.2f}|{dates[0].isoformat()}"),
                "title": f"Hotspot: {len(cluster)} incidents within 10 km / {ST_WINDOW_DAYS}d",
                "description": (
                    f"Spatio-temporal cluster ({dates[0]} to {dates[-1]}) centered near ({clat:.3f}, {clng:.3f})."
                ),
                "confidence": round(min(0.97, 0.65 + 0.05 * len(cluster)), 2),
                "entity_ids": ids,
                "centroid_lat": clat,
                "centroid_lng": clng,
            }
        )

    # 3. Crime Trend & Emerging-Risk Spike Detection (monthly baseline vs latest bucket)
    for (ctype, city), group in by_sig.items():
        if len(group) < 3:
            continue
        monthly: dict[str, list[Entity]] = defaultdict(list)
        for e in group:
            monthly[inc_dates[e.id].strftime("%Y-%m")].append(e)
        if not monthly:
            continue
        ordered_months = sorted(monthly)
        latest_m = ordered_months[-1]
        latest_cnt = len(monthly[latest_m])
        hist_counts = [len(monthly[m]) for m in ordered_months[:-1]]
        mean = (sum(hist_counts) / len(hist_counts)) if hist_counts else 1.0
        var = (sum((x - mean) ** 2 for x in hist_counts) / len(hist_counts)) if hist_counts else 0.0
        std = math.sqrt(var) if var > 0 else 0.5
        z_score = (latest_cnt - mean) / std
        if latest_cnt >= 3 and (z_score >= 1.5 or latest_cnt >= 2.0 * mean):
            coords = [c for c in (resolve_coords(e) for e in monthly[latest_m]) if c is not None]
            clat = sum(c[0] for c in coords) / len(coords) if coords else None
            clng = sum(c[1] for c in coords) / len(coords) if coords else None
            candidates.append(
                {
                    "pattern_type": "emerging_risk_spike",
                    "pattern_key": _pattern_key("spike", f"{ctype}|{city}|{latest_m}"),
                    "title": f"Emerging Risk Spike: {ctype.replace('_', ' ')} in {city} ({latest_m})",
                    "description": (
                        f"{latest_cnt} incidents in {latest_m} vs baseline mean {mean:.1f}/mo (z={z_score:.2f})."
                    ),
                    "confidence": round(min(0.95, 0.60 + min(0.30, z_score * 0.08)), 2),
                    "entity_ids": [e.id for e in monthly[latest_m]],
                    "centroid_lat": clat,
                    "centroid_lng": clng,
                }
            )

    # Deduplicate against existing snapshots while preserving analyst review status
    existing_stmt = select(DetectedPattern)
    if user.role != "admin":
        existing_stmt = existing_stmt.where(DetectedPattern.agency_id == user.agency_id)
    existing_by_key = {
        row.pattern_key: row
        for row in db.scalars(existing_stmt).all()
        if row.pattern_key
    }

    stored_rows: list[DetectedPattern] = []
    for p in candidates[:12]:
        existing = existing_by_key.get(p["pattern_key"])
        if existing is not None:
            if existing.status != "dismissed":
                existing.title = p["title"]
                existing.description = p["description"]
                existing.confidence = p["confidence"]
                existing.entity_ids = p["entity_ids"]
                existing.centroid_lat = p["centroid_lat"]
                existing.centroid_lng = p["centroid_lng"]
            stored_rows.append(existing)
        else:
            row = DetectedPattern(
                pattern_type=p["pattern_type"],
                pattern_key=p["pattern_key"],
                title=p["title"],
                description=p["description"],
                confidence=p["confidence"],
                entity_ids=p["entity_ids"],
                centroid_lat=p["centroid_lat"],
                centroid_lng=p["centroid_lng"],
                status="unreviewed",
                agency_id=user.agency_id,
            )
            db.add(row)
            db.flush()
            existing_by_key[p["pattern_key"]] = row
            stored_rows.append(row)

    db.flush()
    return [_serialize_pattern(r) for r in stored_rows if r.status != "dismissed"]
