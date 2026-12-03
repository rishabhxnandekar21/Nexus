"""Clear old entities/relationships and load fresh real public datasets.

Usage:
    python scripts/load_real_data.py --clear
"""

from __future__ import annotations

import argparse
import csv
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import delete, select

from app.database import SessionLocal
from app.models import (
    Agency,
    CaseFile,
    DetectedPattern,
    Entity,
    IngestJob,
    Relationship,
    ResolutionCandidate,
)

DATA_DIR = Path(__file__).resolve().parents[1] / "data"

COUNTRY_COORDS: dict[str, tuple[float, float]] = {
    "ru": (55.7558, 37.6173),
    "us": (38.9072, -77.0369),
    "gb": (51.5074, -0.1278),
    "in": (28.6139, 77.2090),
    "ae": (25.2048, 55.2708),
    "ch": (47.3769, 8.5417),
    "cy": (35.1856, 33.3823),
    "cn": (39.9042, 116.4074),
    "ir": (35.6892, 51.3890),
    "ua": (50.4501, 30.5234),
    "de": (52.5200, 13.4050),
    "fr": (48.8566, 2.3522),
    "tr": (39.9334, 32.8597),
    "sg": (1.3521, 103.8198),
    "hk": (22.3193, 114.1694),
    "by": (53.9006, 27.5590),
    "kp": (39.0392, 125.7625),
    "ve": (10.4806, -66.9036),
}


def load(clear_existing: bool = True) -> None:
    db = SessionLocal()
    try:
        if clear_existing:
            print("Clearing old entities, relationships, cases, patterns, and resolution candidates...")
            db.execute(delete(ResolutionCandidate))
            db.execute(delete(Relationship))
            db.execute(delete(CaseFile))
            db.execute(delete(IngestJob))
            db.execute(delete(DetectedPattern))
            db.execute(delete(Entity))
            db.commit()

        agencies = {a.code: a.id for a in db.scalars(select(Agency)).all()}
        if not agencies:
            print("No agencies found. Run bootstrap.py first to create agencies/users.")
            return

        country_nodes: dict[str, Entity] = {}
        program_nodes: dict[str, Entity] = {}
        added = 0
        rels = 0

        files_to_load = [
            ("opensanctions_sample.csv", "CENTRAL_BUREAU", "sanctions_watch"),
            ("opensanctions_peps.csv", "TELECOM", "pep_exposure"),
        ]

        for fname, agency_code, crime_tag in files_to_load:
            fpath = DATA_DIR / fname
            if not fpath.exists():
                continue
            agency_id = agencies.get(agency_code) or next(iter(agencies.values()))

            with fpath.open("r", encoding="utf-8") as f:
                reader = csv.DictReader(f)
                for idx, row in enumerate(reader):
                    if idx >= 180:
                        break
                    name = (row.get("name") or "").strip()
                    if not name:
                        continue
                    schema = (row.get("schema") or "Person").lower()
                    etype = "organization" if "company" in schema or "organization" in schema else "person"
                    countries = [c.strip().lower() for c in (row.get("countries") or "").split(";") if c.strip()]
                    primary_c = countries[0] if countries else None
                    coords = COUNTRY_COORDS.get(primary_c) if primary_c else None
                    datasets = [d.strip() for d in (row.get("dataset") or "").split(";") if d.strip()]
                    primary_ds = datasets[0] if datasets else crime_tag

                    ent = Entity(
                        entity_type=etype,
                        name=name[:200],
                        attributes={
                            "source": fname,
                            "datasets": datasets,
                            "aliases": row.get("aliases") or "",
                            "dob": (row.get("birth_date") or "").split(";")[0][:10] or None,
                            "countries": countries,
                        },
                        agency_id=agency_id,
                        source_ref=f"OS/{row.get('id', idx)[:60]}",
                        is_shared=True,
                        latitude=coords[0] if coords else None,
                        longitude=coords[1] if coords else None,
                    )
                    db.add(ent)
                    db.flush()
                    added += 1

                    # Link to country/jurisdiction location node
                    if primary_c:
                        if primary_c not in country_nodes:
                            c_coords = COUNTRY_COORDS.get(primary_c)
                            loc = Entity(
                                entity_type="location",
                                name=f"Jurisdiction: {primary_c.upper()}",
                                attributes={"country_code": primary_c.upper(), "city": primary_c.upper()},
                                agency_id=agency_id,
                                source_ref="OpenSanctions",
                                is_shared=True,
                                latitude=c_coords[0] if c_coords else None,
                                longitude=c_coords[1] if c_coords else None,
                            )
                            db.add(loc)
                            db.flush()
                            country_nodes[primary_c] = loc
                        db.add(
                            Relationship(
                                src_entity_id=ent.id,
                                dst_entity_id=country_nodes[primary_c].id,
                                rel_type="registered_at",
                                confidence=0.95,
                                valid_from=date(2023, 1, 1),
                                source_case=primary_ds[:80],
                                agency_id=agency_id,
                            )
                        )
                        rels += 1

                    # Link to sanction / investigation case node (crime_event)
                    if primary_ds not in program_nodes:
                        c_coords = COUNTRY_COORDS.get(primary_c) if primary_c else None
                        case_ent = Entity(
                            entity_type="crime_event",
                            name=f"Case: {primary_ds}",
                            attributes={"crime_type": crime_tag, "status": "active", "city": primary_c or "global"},
                            agency_id=agency_id,
                            source_ref=f"DS/{primary_ds[:50]}",
                            is_shared=True,
                            latitude=c_coords[0] if c_coords else None,
                            longitude=c_coords[1] if c_coords else None,
                        )
                        db.add(case_ent)
                        db.flush()
                        program_nodes[primary_ds] = case_ent

                    db.add(
                        Relationship(
                            src_entity_id=ent.id,
                            dst_entity_id=program_nodes[primary_ds].id,
                            rel_type="suspect_in" if crime_tag == "sanctions_watch" else "witness_in",
                            confidence=0.9,
                            valid_from=date(2024, 1, 1),
                            source_case=primary_ds[:80],
                            agency_id=agency_id,
                        )
                    )
                    rels += 1

        db.commit()
        print(f"Fresh real dataset loaded: {added} entities (+{len(country_nodes)} locations, +{len(program_nodes)} cases) and {rels} relationships.")
    finally:
        db.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--clear", action="store_true", default=True)
    args = parser.parse_args()
    load(clear_existing=args.clear)
