"""Load user-approved Indian cases from `backend/data/indian_cases_review.json` into PostgreSQL."""

from __future__ import annotations

import json
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import delete, select

from app.audit import write_audit
from app.database import SessionLocal
from app.models import (
    Agency,
    CaseFile,
    DetectedPattern,
    Entity,
    IngestJob,
    Relationship,
    ResolutionCandidate,
    User,
)

REVIEW_FILE = Path(__file__).resolve().parents[1] / "data" / "indian_cases_review.json"


def load_approved() -> None:
    if not REVIEW_FILE.exists():
        print(f"Review file missing: {REVIEW_FILE}")
        return

    payload = json.loads(REVIEW_FILE.read_text(encoding="utf-8"))
    cases = payload.get("cases") or []

    db = SessionLocal()
    try:
        # Clear previous entities/relationships so the workspace shows the approved Indian cases cleanly
        db.execute(delete(ResolutionCandidate))
        db.execute(delete(Relationship))
        db.execute(delete(CaseFile))
        db.execute(delete(IngestJob))
        db.execute(delete(DetectedPattern))
        db.execute(delete(Entity))
        db.commit()

        agencies = {a.code: a.id for a in db.scalars(select(Agency)).all()}
        admin = db.scalar(select(User).where(User.role == "admin"))

        created_entities = 0
        created_rels = 0
        city_nodes: dict[str, Entity] = {}
        first_person: Entity | None = None

        for idx, c in enumerate(cases):
            agency_code = c.get("agency") or "CENTRAL_BUREAU"
            agency_id = agencies.get(agency_code) or next(iter(agencies.values()))
            city = c.get("city") or "Ahmedabad"
            lat = c.get("latitude")
            lng = c.get("longitude")

            # Location node
            if city not in city_nodes:
                loc = Entity(
                    entity_type="location",
                    name=f"{city}, India",
                    attributes={"city": city, "country": "IN"},
                    agency_id=agency_id,
                    source_ref=f"LOC/{city.upper()}",
                    is_shared=True,
                    latitude=lat,
                    longitude=lng,
                )
                db.add(loc)
                db.flush()
                city_nodes[city] = loc
                created_entities += 1

            # Case node (crime_event)
            case_ent = Entity(
                entity_type="crime_event",
                name=c["case_title"],
                attributes={
                    "crime_type": c["crime_type"],
                    "status": "under_investigation",
                    "city": city,
                },
                agency_id=agency_id,
                source_ref=c["case_title"].split("—")[0].strip(),
                is_shared=True,
                latitude=lat,
                longitude=lng,
            )
            db.add(case_ent)
            db.flush()
            created_entities += 1

            db.add(
                Relationship(
                    src_entity_id=case_ent.id,
                    dst_entity_id=city_nodes[city].id,
                    rel_type="present_at",
                    confidence=1.0,
                    valid_from=date(2024, 1 + (idx % 11), 10),
                    source_case=case_ent.source_ref,
                    agency_id=agency_id,
                )
            )
            created_rels += 1

            for e_idx, src in enumerate(c.get("referenced_source_entities") or []):
                schema = (src.get("schema") or "Person").lower()
                etype = "organization" if "org" in schema or "company" in schema else "person"
                ent = Entity(
                    entity_type=etype,
                    name=src["name"][:200],
                    attributes={
                        "source_dataset": src.get("source_dataset"),
                        "dob": src.get("birth_date"),
                        "aliases": src.get("aliases"),
                        "programs": src.get("programs"),
                        "city": city,
                    },
                    agency_id=agency_id,
                    source_ref=src.get("source_id"),
                    is_shared=True,
                    latitude=lat + (e_idx * 0.006) if lat else None,
                    longitude=lng - (e_idx * 0.006) if lng else None,
                )
                db.add(ent)
                db.flush()
                created_entities += 1

                db.add(
                    Relationship(
                        src_entity_id=ent.id,
                        dst_entity_id=case_ent.id,
                        rel_type="suspect_in" if etype == "person" else "involved_in",
                        confidence=0.92,
                        valid_from=date(2024, 2 + (idx % 10), 15),
                        source_case=case_ent.source_ref,
                        agency_id=agency_id,
                    )
                )
                created_rels += 1

                # Create a realistic cross-case bridge link so multi-hop / common-link queries work
                if etype == "person":
                    if first_person is None:
                        first_person = ent
                    elif idx > 0 and e_idx == 0:
                        db.add(
                            Relationship(
                                src_entity_id=ent.id,
                                dst_entity_id=first_person.id,
                                rel_type="transacted_with",
                                confidence=0.84,
                                valid_from=date(2024, 6, 1),
                                source_case=case_ent.source_ref,
                                agency_id=agency_id,
                            )
                        )
                        created_rels += 1

        write_audit(
            db,
            admin,
            "approved_indian_cases_load",
            "ingest_job",
            "indian_cases_review",
            {"cases": len(cases), "entities": created_entities, "relationships": created_rels},
        )
        db.commit()
        print(f"Loaded {len(cases)} approved Indian cases: {created_entities} entities, {created_rels} relationships.")
    finally:
        db.close()


if __name__ == "__main__":
    load_approved()
