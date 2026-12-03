"""Live geospatial incident mapping endpoint (F3)."""

from datetime import date

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit import audited
from app.database import get_db
from app.graph import build_graph, entity_scope
from app.models import Agency, Entity, User

router = APIRouter(prefix="/api/map", tags=["map"])

# Default coordinates for common Indian cities in seeded/mock data when explicit
# lat/lng is missing so incidents still map cleanly if city is present.
CITY_CENTROIDS: dict[str, tuple[float, float]] = {
    "ahmedabad": (23.0225, 72.5714),
    "surat": (21.1702, 72.8311),
    "vadodara": (22.3072, 73.1812),
    "rajkot": (22.3039, 70.8022),
    "bhavnagar": (21.7645, 72.1519),
    "jamnagar": (22.4707, 70.0577),
    "gandhinagar": (23.2156, 72.6369),
    "junagadh": (21.5222, 70.4579),
    "anand": (22.5645, 72.9289),
    "mehsana": (23.5880, 72.3693),
    "bharuch": (21.7051, 72.9959),
    "navsari": (20.9467, 72.9520),
    "morbi": (22.8173, 70.8377),
    "mumbai": (19.0760, 72.8777),
    "delhi": (28.6139, 77.2090),
    "bengaluru": (12.9716, 77.5946),
}


def resolve_coords(entity: Entity) -> tuple[float, float] | None:
    if entity.latitude is not None and entity.longitude is not None:
        return (entity.latitude, entity.longitude)
    attrs = entity.attributes or {}
    if attrs.get("lat") is not None and attrs.get("lng") is not None:
        return (float(attrs["lat"]), float(attrs["lng"]))
    city = str(attrs.get("city") or attrs.get("district") or "").strip().lower()
    if city in CITY_CENTROIDS:
        lat, lng = CITY_CENTROIDS[city]
        # Deterministic small offset by id so markers in the same city do not stack identically.
        jitter = ((entity.id % 17) - 8) * 0.004
        return (lat + jitter, lng - jitter)
    return None


@router.get("/incidents")
def list_map_incidents(
    case_id: int | None = Query(default=None),
    date_from: date | None = Query(default=None, alias="from"),
    date_to: date | None = Query(default=None, alias="to"),
    user: User = Depends(audited("read_map", "map")),
    db: Session = Depends(get_db),
) -> dict:
    """Return scoped geospatial points for incidents and locations."""
    if case_id is not None or date_from is not None or date_to is not None:
        graph = build_graph(
            db, user, center_id=case_id, depth=2, date_from=date_from, date_to=date_to
        )
        visible_ids = set(graph.nodes)
    else:
        visible_ids = None

    stmt = (
        select(Entity, Agency.code)
        .join(Agency, Agency.id == Entity.agency_id)
        .where(
            Entity.is_deleted.is_(False),
            Entity.entity_type.in_(["crime_event", "location"]),
        )
    )
    scope = entity_scope(user)
    if scope is not None:
        stmt = stmt.where(scope)
    if visible_ids is not None:
        if not visible_ids:
            return {"points": []}
        stmt = stmt.where(Entity.id.in_(visible_ids))

    points = []
    for entity, code in db.execute(stmt).all():
        coords = resolve_coords(entity)
        if coords is None:
            continue
        points.append(
            {
                "id": entity.id,
                "name": entity.name,
                "entity_type": entity.entity_type,
                "agency_code": code,
                "source_ref": entity.source_ref,
                "latitude": coords[0],
                "longitude": coords[1],
                "attributes": entity.attributes or {},
            }
        )
    return {"points": points}
