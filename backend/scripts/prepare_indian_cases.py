"""Prepare Indian-context cases referencing real OpenSanctions (`countries=in`) records.

Saves a preview to `backend/data/indian_cases_review.json` WITHOUT modifying PostgreSQL,
so the user can review and approve the data before ingestion.
"""

from __future__ import annotations

import csv
import io
import json
import urllib.request
from pathlib import Path

DATA_DIR = Path(__file__).resolve().parents[1] / "data"

INDIAN_CITIES = [
    ("Ahmedabad", 23.0225, 72.5714),
    ("Mumbai", 19.0760, 72.8777),
    ("Delhi", 28.6139, 77.2090),
    ("Surat", 21.1702, 72.8311),
    ("Vadodara", 22.3072, 73.1812),
    ("Bengaluru", 12.9716, 77.5946),
    ("Pune", 18.5204, 73.8567),
    ("Jaipur", 26.9124, 75.7873),
]

SOURCES = [
    ("sanctions", "https://data.opensanctions.org/datasets/latest/sanctions/targets.simple.csv"),
    ("peps", "https://data.opensanctions.org/datasets/latest/peps/targets.simple.csv"),
]


def fetch_indian_records(target_count: int = 25) -> list[dict]:
    records: list[dict] = []
    for tag, url in SOURCES:
        req = urllib.request.Request(url, headers={"User-Agent": "Nexus-Research/2.0"})
        with urllib.request.urlopen(req, timeout=40) as resp:
            stream = io.TextIOWrapper(resp, encoding="utf-8", errors="replace")
            reader = csv.DictReader(stream)
            for idx, row in enumerate(reader):
                if idx > 15000:
                    break
                countries = [c.strip().lower() for c in (row.get("countries") or "").split(";") if c.strip()]
                if "in" in countries:
                    records.append(
                        {
                            "source_dataset": f"opensanctions_{tag}",
                            "source_id": row.get("id", ""),
                            "name": (row.get("name") or "").strip(),
                            "schema": row.get("schema", "Person"),
                            "birth_date": (row.get("birth_date") or "").split(";")[0][:10] or None,
                            "aliases": row.get("aliases") or "",
                            "programs": row.get("dataset") or "",
                        }
                    )
                    if len(records) >= target_count:
                        return records
    return records


def build_review_package() -> Path:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    indian_sources = fetch_indian_records(target_count=24)

    # Group into 6 Indian investigative/compliance cases referencing real OpenSanctions IDs
    case_templates = [
        ("FIR/2024/IN-0101 — Cross-Border Shell & Sanctions Link", "financial_fraud", "CENTRAL_BUREAU"),
        ("FIR/2024/IN-0204 — Port Logistics & PEP Network Review", "pep_disclosure", "CENTRAL_BUREAU"),
        ("CDR/2024/IN-0312 — Telecom Roaming & Financial Intermediary", "telecom_intercept", "TELECOM"),
        ("RTO/2024/IN-0418 — Highway Accident & Fleet Ownership Trace", "accident_report", "RTO"),
        ("FIR/2025/IN-0509 — Hawala & Sanctioned Entity Overlap", "money_laundering", "CENTRAL_BUREAU"),
        ("RTO/2025/IN-0615 — Commercial Carrier Cluster Incident", "accident_report", "RTO"),
    ]

    cases = []
    for i, (title, crime_type, agency) in enumerate(case_templates):
        city_name, lat, lng = INDIAN_CITIES[i % len(INDIAN_CITIES)]
        linked = indian_sources[i * 4 : (i + 1) * 4]
        cases.append(
            {
                "case_title": title,
                "crime_type": crime_type,
                "agency": agency,
                "city": city_name,
                "latitude": lat,
                "longitude": lng,
                "referenced_source_entities": linked,
            }
        )

    out_path = DATA_DIR / "indian_cases_review.json"
    out_path.write_text(
        json.dumps({"total_source_entities": len(indian_sources), "cases": cases}, indent=2),
        encoding="utf-8",
    )
    print(f"Prepared {len(cases)} Indian cases referencing {len(indian_sources)} real OpenSanctions (IN) records at {out_path}")
    return out_path


if __name__ == "__main__":
    build_review_package()
