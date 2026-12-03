"""Incident & accident pattern recognition engine (F7)."""

from __future__ import annotations

from collections import defaultdict

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.analysis import _haversine_km
from app.graph import entity_scope
from app.models import DetectedPattern, Entity, User
from app.routers.map import resolve_coords


def detect_and_store_patterns(db: Session, user: User) -> list[dict]:
    """Detect spatial hotspots and recurring crime/accident signatures."""
    stmt = select(Entity).where(
        Entity.entity_type == "crime_event",
        Entity.is_deleted.is_(False),
    )
    scope = entity_scope(user)
    if scope is not None:
        stmt = stmt.where(scope)
    incidents = list(db.scalars(stmt).all())
    if not incidents:
        return []

    patterns: list[dict] = []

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
        coords = [resolve_coords(e) for e in group]
        valid_coords = [c for c in coords if c is not None]
        clat = sum(c[0] for c in valid_coords) / len(valid_coords) if valid_coords else None
        clng = sum(c[1] for c in valid_coords) / len(valid_coords) if valid_coords else None
        patterns.append(
            {
                "pattern_type": "modus_operandi_cluster",
                "title": f"{len(group)}x {ctype.replace('_', ' ')} in {city}",
                "description": f"Recurring {ctype.replace('_', ' ')} signature across {len(group)} recorded incidents in {city}.",
                "confidence": round(min(0.95, 0.55 + 0.08 * len(group)), 2),
                "entity_ids": [e.id for e in group],
                "centroid_lat": clat,
                "centroid_lng": clng,
            }
        )

    # 2. Spatial proximity hotspot clustering using scikit-learn DBSCAN (Haversine, 10 km radius)
    mapped = [(e, resolve_coords(e)) for e in incidents]
    mapped = [(e, c) for e, c in mapped if c is not None]
    if len(mapped) >= 3:
        try:
            import math
            import numpy as np
            from sklearn.cluster import DBSCAN

            coords_rad = np.radians([[c[0], c[1]] for _, c in mapped])
            labels = DBSCAN(eps=10.0 / 6371.0, min_samples=3, metric="haversine").fit_predict(coords_rad)
            by_cluster: dict[int, list[tuple[Entity, tuple[float, float]]]] = defaultdict(list)
            for (ent, coord), lbl in zip(mapped, labels):
                if lbl != -1:
                    by_cluster[int(lbl)].append((ent, coord))
            for _, items in sorted(by_cluster.items(), key=lambda kv: len(kv[1]), reverse=True):
                clat = sum(c[0] for _, c in items) / len(items)
                clng = sum(c[1] for _, c in items) / len(items)
                patterns.append(
                    {
                        "pattern_type": "spatial_hotspot_dbscan",
                        "title": f"DBSCAN Spatial Hotspot ({len(items)} incidents within 10 km)",
                        "description": f"Density-based cluster of {len(items)} incidents centered near ({clat:.3f}, {clng:.3f}).",
                        "confidence": round(min(0.97, 0.62 + 0.05 * len(items)), 2),
                        "entity_ids": [ent.id for ent, _ in items],
                        "centroid_lat": clat,
                        "centroid_lng": clng,
                    }
                )
        except Exception:
            visited: set[int] = set()
            for e, (lat, lng) in mapped:
                if e.id in visited:
                    continue
                cluster = [e]
                for other, (olat, olng) in mapped:
                    if other.id != e.id and _haversine_km(lat, lng, olat, olng) <= 10.0:
                        cluster.append(other)
                if len(cluster) >= 3:
                    for item in cluster:
                        visited.add(item.id)
                    patterns.append(
                        {
                            "pattern_type": "spatial_hotspot",
                            "title": f"Spatial Hotspot ({len(cluster)} incidents within 10 km)",
                            "description": f"Dense cluster of {len(cluster)} incidents around ({lat:.3f}, {lng:.3f}).",
                            "confidence": round(min(0.96, 0.60 + 0.05 * len(cluster)), 2),
                            "entity_ids": [item.id for item in cluster],
                            "centroid_lat": lat,
                            "centroid_lng": lng,
                        }
                    )

    # Persist latest snapshot
    for p in patterns[:10]:
        db.add(
            DetectedPattern(
                pattern_type=p["pattern_type"],
                title=p["title"],
                description=p["description"],
                confidence=p["confidence"],
                entity_ids=p["entity_ids"],
                centroid_lat=p["centroid_lat"],
                centroid_lng=p["centroid_lng"],
                agency_id=user.agency_id,
            )
        )
    db.flush()
    return patterns[:10]
