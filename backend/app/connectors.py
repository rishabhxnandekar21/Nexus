"""Source connector adapters for Data Intelligence (Police, Gov Registry, External Feeds).

All connectors stage normalized records into `ingest_jobs` (`pending_approval`)
so human review and approval are mandatory before anything reaches the live graph.
"""

from __future__ import annotations

import csv
import hashlib
import json
from pathlib import Path
from typing import Any

DATA_DIR = Path(__file__).resolve().parents[1] / "data"

CONNECTOR_CATALOG: dict[str, dict[str, str]] = {
    "police_fir": {
        "name": "Police FIR & Incident Feed",
        "source_type": "Police Systems",
        "domain": "police_fir",
        "description": "Stages recent FIR incident reports, named suspects, and incident locations.",
    },
    "gov_rto": {
        "name": "Gov RTO Vehicle Registry",
        "source_type": "Government Registry",
        "domain": "vehicle_registry",
        "description": "Stages registered vehicles, plate numbers, owners, and registration jurisdictions.",
    },
    "telecom_cdr": {
        "name": "Telecom CDR Intercept Feed",
        "source_type": "Approved External / Telecom",
        "domain": "telecom_cdr",
        "description": "Stages dated caller-to-callee call detail links and cell tower locations.",
    },
    "opensanctions": {
        "name": "OpenSanctions Watchlist Feed",
        "source_type": "Approved External Registry",
        "domain": "sanctions_watch",
        "description": "Stages entities from OpenSanctions targets CSV and checks cross-DB name overlaps.",
    },
}


def run_connector(connector_name: str, limit: int = 12) -> tuple[str, str, str, str, dict[str, Any]]:
    """Return (filename, fmt, domain, raw_text, extracted_dict) for a connector."""
    if connector_name not in CONNECTOR_CATALOG:
        raise ValueError(f"Unknown connector: {connector_name}")

    if connector_name == "police_fir":
        extracted = {
            "entities": [
                {
                    "temp_id": "e1",
                    "entity_type": "crime_event",
                    "name": "FIR/2026/GJ-0912 — Highway Cargo Hijacking",
                    "latitude": 23.035,
                    "longitude": 72.585,
                    "source_ref": "FIR/2026/GJ-0912",
                    "attributes": {"crime_type": "cargo_theft", "city": "Ahmedabad", "date": "2026-10-18", "status": "active"},
                },
                {
                    "temp_id": "e2",
                    "entity_type": "person",
                    "name": "Vikram Solanki",
                    "latitude": 23.0225,
                    "longitude": 72.5714,
                    "source_ref": "FIR/2026/GJ-0912",
                    "attributes": {"city": "Ahmedabad", "role": "suspect"},
                },
                {
                    "temp_id": "e3",
                    "entity_type": "vehicle",
                    "name": "GJ-01-HT-8842",
                    "latitude": None,
                    "longitude": None,
                    "source_ref": "FIR/2026/GJ-0912",
                    "attributes": {"plate": "GJ-01-HT-8842", "vehicle_type": "truck"},
                },
                {
                    "temp_id": "e4",
                    "entity_type": "location",
                    "name": "Sarkhej-Gandhinagar Highway Junction",
                    "latitude": 23.035,
                    "longitude": 72.585,
                    "source_ref": "FIR/2026/GJ-0912",
                    "attributes": {"city": "Ahmedabad"},
                },
            ],
            "relationships": [
                {"src_temp_id": "e2", "dst_temp_id": "e1", "rel_type": "suspect_in", "valid_from": "2026-10-18", "confidence": 0.9},
                {"src_temp_id": "e3", "dst_temp_id": "e1", "rel_type": "present_at", "valid_from": "2026-10-18", "confidence": 0.92},
                {"src_temp_id": "e1", "dst_temp_id": "e4", "rel_type": "present_at", "valid_from": "2026-10-18", "confidence": 1.0},
            ],
        }
        raw = json.dumps(extracted, indent=2)
        return ("connector_police_fir_sync.json", "connector_json", "police_fir", raw, extracted)

    if connector_name == "gov_rto":
        extracted = {
            "entities": [
                {
                    "temp_id": "e1",
                    "entity_type": "vehicle",
                    "name": "GJ-01-HT-8842",
                    "latitude": None,
                    "longitude": None,
                    "source_ref": "RTO/GJ01/44920",
                    "attributes": {"plate": "GJ-01-HT-8842", "model": "Tata Prima 4028", "city": "Ahmedabad"},
                },
                {
                    "temp_id": "e2",
                    "entity_type": "person",
                    "name": "Vikram Solanki",
                    "latitude": None,
                    "longitude": None,
                    "source_ref": "RTO/GJ01/44920",
                    "attributes": {"city": "Ahmedabad", "address": "14 Naroda Industrial Estate, Ahmedabad"},
                },
                {
                    "temp_id": "e3",
                    "entity_type": "location",
                    "name": "Naroda Industrial Estate, Ahmedabad",
                    "latitude": 23.071,
                    "longitude": 72.648,
                    "source_ref": "RTO/GJ01/44920",
                    "attributes": {"city": "Ahmedabad"},
                },
            ],
            "relationships": [
                {"src_temp_id": "e2", "dst_temp_id": "e1", "rel_type": "owns", "valid_from": "2024-03-10", "confidence": 0.98},
                {"src_temp_id": "e1", "dst_temp_id": "e3", "rel_type": "registered_at", "valid_from": "2024-03-10", "confidence": 0.98},
            ],
        }
        raw = json.dumps(extracted, indent=2)
        return ("connector_gov_rto_sync.json", "connector_json", "vehicle_registry", raw, extracted)

    if connector_name == "telecom_cdr":
        extracted = {
            "entities": [
                {"temp_id": "e1", "entity_type": "phone", "name": "+91 98250 77410", "latitude": None, "longitude": None, "source_ref": "CDR/2026/OCT-81", "attributes": {"carrier": "Jio-GJ"}},
                {"temp_id": "e2", "entity_type": "phone", "name": "+91 98251 33902", "latitude": None, "longitude": None, "source_ref": "CDR/2026/OCT-81", "attributes": {"carrier": "Airtel-GJ"}},
                {"temp_id": "e3", "entity_type": "person", "name": "Vikram Solanki", "latitude": None, "longitude": None, "source_ref": "CDR/2026/OCT-81", "attributes": {"city": "Ahmedabad"}},
                {"temp_id": "e4", "entity_type": "location", "name": "Bharuch Toll Tower #19", "latitude": 21.7051, "longitude": 72.9959, "source_ref": "CDR/2026/OCT-81", "attributes": {"city": "Bharuch"}},
            ],
            "relationships": [
                {"src_temp_id": "e3", "dst_temp_id": "e1", "rel_type": "owns", "valid_from": "2025-01-15", "confidence": 0.95},
                {"src_temp_id": "e1", "dst_temp_id": "e2", "rel_type": "called", "valid_from": "2026-10-18", "confidence": 0.96},
                {"src_temp_id": "e1", "dst_temp_id": "e4", "rel_type": "present_at", "valid_from": "2026-10-18", "confidence": 0.88},
            ],
        }
        raw = json.dumps(extracted, indent=2)
        return ("connector_telecom_cdr_sync.json", "connector_json", "telecom_cdr", raw, extracted)

    # OpenSanctions public watchlist adapter
    csv_path = DATA_DIR / "opensanctions_sample.csv"
    entities: list[dict[str, Any]] = []
    relationships: list[dict[str, Any]] = []
    raw_lines: list[str] = []

    if csv_path.exists():
        with csv_path.open("r", encoding="utf-8", errors="replace") as f:
            reader = csv.DictReader(f)
            country_map: dict[str, str] = {}
            for idx, row in enumerate(reader):
                if idx >= limit:
                    break
                name = (row.get("name") or "").strip()
                if not name:
                    continue
                schema = (row.get("schema") or "Person").lower()
                etype = "organization" if any(k in schema for k in ("org", "company", "vessel")) else "person"
                tid = f"e{len(entities) + 1}"
                entities.append(
                    {
                        "temp_id": tid,
                        "entity_type": etype,
                        "name": name[:200],
                        "latitude": None,
                        "longitude": None,
                        "source_ref": f"OS/{(row.get('id') or idx)}"[:80],
                        "attributes": {
                            "dataset": row.get("dataset") or "",
                            "countries": row.get("countries") or "",
                            "aliases": (row.get("aliases") or "")[:200],
                        },
                    }
                )
                raw_lines.append(f"{name} [{etype}] ({row.get('countries') or 'global'})")
                countries = [c.strip().upper() for c in (row.get("countries") or "").split(";") if c.strip()]
                if countries:
                    cc = countries[0]
                    if cc not in country_map:
                        ctid = f"e{len(entities) + 1}"
                        country_map[cc] = ctid
                        entities.append(
                            {
                                "temp_id": ctid,
                                "entity_type": "location",
                                "name": f"Jurisdiction: {cc}",
                                "latitude": None,
                                "longitude": None,
                                "source_ref": "OpenSanctions",
                                "attributes": {"country_code": cc},
                            }
                        )
                    relationships.append(
                        {
                            "src_temp_id": tid,
                            "dst_temp_id": country_map[cc],
                            "rel_type": "registered_at",
                            "valid_from": "2026-01-01",
                            "confidence": 0.9,
                        }
                    )

    raw_text = "\n".join(raw_lines) if raw_lines else "OpenSanctions sample file not present."
    return ("connector_opensanctions_sync.csv", "connector_csv", "sanctions_watch", raw_text, {"entities": entities, "relationships": relationships})


def payload_digest(extracted: dict[str, Any], raw_text: str) -> str:
    blob = json.dumps({"raw_text": raw_text[:4000], "extracted": extracted}, sort_keys=True)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()
