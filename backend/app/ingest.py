"""Universal multi-format ingestion, AI extraction, authenticity scoring & link analysis (F1)."""

from __future__ import annotations

import io
import json
import re
from datetime import date
from typing import Any

import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.graph import entity_scope
from app.models import Entity, User
from app.routers.map import CITY_CENTROIDS

PHONE_RE = re.compile(r"(?:\+91[\s-]?)?[6-9]\d{4}[\s-]?\d{5}")
PLATE_RE = re.compile(r"\b[A-Z]{2}[-\s]?\d{2}[-\s]?[A-Z]{1,2}[-\s]?\d{4}\b")
FIR_RE = re.compile(r"\b(?:FIR|CASE|CR)[/-]\d{4}[/-]\d+\b", re.IGNORECASE)
DATE_RE = re.compile(r"\b(20\d{2}-\d{2}-\d{2})\b")
KNOWN_DOMAINS = {
    "accident_report", "police_fir", "telecom_cdr", "vehicle_registry",
    "witness_statement", "general_intelligence", "sanctions_watch",
}


def parse_file(filename: str, raw_bytes: bytes) -> tuple[str, str, list[dict[str, Any]]]:
    """Extract (detected_format, raw_text, structured_rows) from any supported file."""
    lower = filename.lower()
    if lower.endswith(".csv") or lower.endswith(".tsv"):
        sep = "\t" if lower.endswith(".tsv") else ","
        df = pd.read_csv(io.BytesIO(raw_bytes), sep=sep).fillna("")
        rows = df.to_dict(orient="records")
        return ("tsv" if sep == "\t" else "csv", df.to_csv(index=False)[:8000], rows)

    if lower.endswith(".xlsx") or lower.endswith(".xls"):
        df = pd.read_excel(io.BytesIO(raw_bytes)).fillna("")
        rows = df.to_dict(orient="records")
        return ("xlsx", df.to_csv(index=False)[:8000], rows)

    if lower.endswith(".json"):
        parsed = json.loads(raw_bytes.decode("utf-8", errors="replace"))
        rows = parsed if isinstance(parsed, list) else [parsed]
        return ("json", json.dumps(parsed, indent=2)[:8000], rows)

    if lower.endswith(".pdf"):
        try:
            from pypdf import PdfReader

            reader = PdfReader(io.BytesIO(raw_bytes))
            text = "\n".join(page.extract_text() or "" for page in reader.pages).strip()
            return ("pdf", text[:16000], [])
        except Exception as exc:
            return ("pdf", f"[PDF parse fallback: {exc}]", [])

    if lower.endswith((".png", ".jpg", ".jpeg", ".webp")):
        try:
            import pytesseract  # type: ignore
            from PIL import Image  # type: ignore

            img = Image.open(io.BytesIO(raw_bytes))
            text = pytesseract.image_to_string(img).strip()
            return ("image_ocr", text[:16000], [])
        except Exception as exc:
            return ("image", f"[Image OCR unavailable on host: {exc}]", [])

    text = raw_bytes.decode("utf-8", errors="replace").strip()
    fmt = "txt" if lower.endswith(".txt") else "document"
    return (fmt, text[:16000], [])


def _detect_domain(filename: str, raw_text: str) -> str:
    sample = f"{filename} {raw_text[:1500]}".lower()
    if any(k in sample for k in ("accident", "collision", "highway", "casualty", "traffic")):
        return "accident_report"
    if any(k in sample for k in ("fir", "accused", "suspect", "ipc", "chargesheet", "theft")):
        return "police_fir"
    if any(k in sample for k in ("cdr", "caller", "callee", "imei", "tower", "telecom")):
        return "telecom_cdr"
    if any(k in sample for k in ("rto", "chassis", "plate", "registration", "vehicle")):
        return "vehicle_registry"
    if any(k in sample for k in ("witness", "statement", "testimony")):
        return "witness_statement"
    return "general_intelligence"


def _extract_from_rows(rows: list[dict[str, Any]], domain: str) -> dict[str, Any]:
    entities: list[dict[str, Any]] = []
    relationships: list[dict[str, Any]] = []
    by_key: dict[tuple[str, str], str] = {}
    seen_edges: set[tuple[str, str, str]] = set()

    def ensure_entity(
        etype: str,
        name: str,
        lat: float | None = None,
        lng: float | None = None,
        source_ref: str | None = None,
        attrs: dict[str, Any] | None = None,
    ) -> str:
        clean = name.strip()[:200]
        key = (etype, clean.lower())
        if key in by_key:
            return by_key[key]
        tid = f"e{len(entities) + 1}"
        by_key[key] = tid
        entities.append(
            {
                "temp_id": tid,
                "entity_type": etype,
                "name": clean,
                "latitude": lat,
                "longitude": lng,
                "source_ref": source_ref[:100] if source_ref else None,
                "attributes": attrs or {},
            }
        )
        return tid

    def ensure_edge(src_id: str, dst_id: str, rel_type: str, vdate: str, conf: float = 0.85) -> None:
        if src_id == dst_id or (src_id, dst_id, rel_type) in seen_edges:
            return
        seen_edges.add((src_id, dst_id, rel_type))
        relationships.append(
            {
                "src_temp_id": src_id,
                "dst_temp_id": dst_id,
                "rel_type": rel_type,
                "valid_from": vdate,
                "confidence": conf,
            }
        )

    for idx, row in enumerate(rows[:100]):
        norm = {str(k).strip().lower(): v for k, v in row.items()}
        raw_date = str(norm.get("date") or norm.get("valid_from") or "").strip()[:10]
        vdate = raw_date if DATE_RE.fullmatch(raw_date) else date.today().isoformat()
        src_ref = str(norm.get("source_ref") or norm.get("fir") or norm.get("case_ref") or "").strip() or None

        lat = norm.get("latitude") or norm.get("lat")
        lng = norm.get("longitude") or norm.get("lng")
        try:
            lat_f = float(lat) if lat not in ("", None) else None
            lng_f = float(lng) if lng not in ("", None) else None
        except (TypeError, ValueError):
            lat_f, lng_f = None, None

        city = str(norm.get("city") or norm.get("district") or "").strip()
        if lat_f is None and city.lower() in CITY_CENTROIDS:
            lat_f, lng_f = CITY_CENTROIDS[city.lower()]

        # Extract relational pairs if present in structured columns (CDR / RTO / FIR CSVs)
        caller = str(norm.get("caller") or norm.get("from_phone") or "").strip()
        callee = str(norm.get("callee") or norm.get("to_phone") or "").strip()
        if caller and callee:
            c1 = ensure_entity("phone", caller, source_ref=src_ref)
            c2 = ensure_entity("phone", callee, source_ref=src_ref)
            ensure_edge(c1, c2, "called", vdate, 0.92)

        person_name = str(norm.get("person") or norm.get("suspect") or norm.get("owner") or "").strip()
        plate = str(norm.get("plate") or norm.get("vehicle") or "").strip().upper()
        phone_val = str(norm.get("phone") or "").strip()
        case_title = str(norm.get("case") or norm.get("fir") or norm.get("incident") or "").strip()

        person_tid = None
        if person_name:
            person_tid = ensure_entity("person", person_name, lat_f, lng_f, src_ref, {"city": city} if city else {})
        if plate:
            veh_tid = ensure_entity("vehicle", plate, source_ref=src_ref, attrs={"plate": plate})
            if person_tid:
                ensure_edge(person_tid, veh_tid, "owns", vdate, 0.92)
        if phone_val and not (caller and callee):
            ph_tid = ensure_entity("phone", phone_val, source_ref=src_ref)
            if person_tid:
                ensure_edge(person_tid, ph_tid, "owns", vdate, 0.9)
        if case_title:
            case_tid = ensure_entity(
                "crime_event",
                case_title,
                lat_f,
                lng_f,
                src_ref or case_title,
                {"crime_type": str(norm.get("crime_type") or domain), "city": city, "date": vdate},
            )
            if person_tid:
                ensure_edge(person_tid, case_tid, "suspect_in", vdate, 0.85)
            if plate:
                ensure_edge(by_key[("vehicle", plate.lower())], case_tid, "present_at", vdate, 0.85)

        if city:
            loc_tid = ensure_entity("location", city, lat_f, lng_f, src_ref, {"city": city})
            if person_tid:
                ensure_edge(person_tid, loc_tid, "registered_at", vdate, 0.8)

        # Fallback generic single entity when row uses generic `name` + `entity_type`
        if not (caller or callee or person_name or plate or phone_val or case_title):
            name = str(norm.get("name") or norm.get("title") or f"Record #{idx + 1}").strip()
            etype = str(norm.get("entity_type") or norm.get("type") or "").strip().lower()
            if etype not in ("person", "vehicle", "location", "phone", "organization", "crime_event"):
                if "accident" in domain or "fir" in domain:
                    etype = "crime_event" if idx == 0 or norm.get("crime_type") else "person"
                elif "cdr" in domain:
                    etype = "phone"
                elif "vehicle" in domain:
                    etype = "vehicle"
                else:
                    etype = "person"
            attrs = {k: v for k, v in norm.items() if k not in ("name", "entity_type", "lat", "lng", "latitude", "longitude") and v != ""}
            ensure_entity(etype, name, lat_f, lng_f, src_ref, attrs)

    return {"entities": entities, "relationships": relationships}


def _extract_from_text(raw_text: str, domain: str, filename: str) -> dict[str, Any]:
    entities: list[dict[str, Any]] = []
    relationships: list[dict[str, Any]] = []

    firs = FIR_RE.findall(raw_text)
    dates = DATE_RE.findall(raw_text)
    event_date = dates[0] if dates else date.today().isoformat()

    # Create primary incident/case node if domain is FIR or accident
    case_temp_id = None
    if domain in ("police_fir", "accident_report", "witness_statement"):
        case_temp_id = "e1"
        city_match = next((c for c in CITY_CENTROIDS if c in raw_text.lower()), None)
        lat, lng = CITY_CENTROIDS[city_match] if city_match else (None, None)
        entities.append(
            {
                "temp_id": case_temp_id,
                "entity_type": "crime_event",
                "name": f"{firs[0] if firs else filename} ({domain.replace('_', ' ')})",
                "latitude": lat,
                "longitude": lng,
                "source_ref": firs[0] if firs else filename[:80],
                "attributes": {"crime_type": domain, "date": event_date, "city": city_match},
            }
        )

    for phone in sorted(set(PHONE_RE.findall(raw_text)))[:15]:
        tid = f"e{len(entities) + 1}"
        entities.append(
            {
                "temp_id": tid,
                "entity_type": "phone",
                "name": phone.strip(),
                "latitude": None,
                "longitude": None,
                "source_ref": firs[0] if firs else None,
                "attributes": {},
            }
        )
        if case_temp_id:
            relationships.append(
                {
                    "src_temp_id": tid,
                    "dst_temp_id": case_temp_id,
                    "rel_type": "present_at",
                    "valid_from": event_date,
                    "confidence": 0.85,
                }
            )

    for plate in sorted(set(PLATE_RE.findall(raw_text)))[:15]:
        tid = f"e{len(entities) + 1}"
        entities.append(
            {
                "temp_id": tid,
                "entity_type": "vehicle",
                "name": plate.upper().replace(" ", "-"),
                "latitude": None,
                "longitude": None,
                "source_ref": firs[0] if firs else None,
                "attributes": {"plate": plate.upper()},
            }
        )
        if case_temp_id:
            relationships.append(
                {
                    "src_temp_id": tid,
                    "dst_temp_id": case_temp_id,
                    "rel_type": "present_at",
                    "valid_from": event_date,
                    "confidence": 0.9,
                }
            )

    # Extract capitalized multi-word person names heuristically
    person_candidates = re.findall(r"\b([A-Z][a-z]{2,15}\s+[A-Z][a-z]{2,15}(?:\s+[A-Z][a-z]{2,15})?)\b", raw_text)
    stop_phrases = {"Police Station", "Gujarat Police", "High Court", "National Highway", "Case Report"}
    for pname in list(dict.fromkeys(person_candidates))[:15]:
        if pname in stop_phrases:
            continue
        tid = f"e{len(entities) + 1}"
        entities.append(
            {
                "temp_id": tid,
                "entity_type": "person",
                "name": pname,
                "latitude": None,
                "longitude": None,
                "source_ref": firs[0] if firs else None,
                "attributes": {},
            }
        )
        if case_temp_id:
            relationships.append(
                {
                    "src_temp_id": tid,
                    "dst_temp_id": case_temp_id,
                    "rel_type": "suspect_in",
                    "valid_from": event_date,
                    "confidence": 0.8,
                }
            )

    return {"entities": entities, "relationships": relationships}


def classify_and_extract(filename: str, raw_text: str, rows: list[dict[str, Any]]) -> tuple[str, dict[str, Any]]:
    """Classify document domain and extract entities/relationships (LLM if configured, else deterministic)."""
    domain = _detect_domain(filename, raw_text)
    if rows:
        return domain, _extract_from_rows(rows, domain)

    if settings.llm_api_key or settings.ollama_url:
        try:
            from app import llm

            prompt = (
                "Extract entities and relationships from this investigative document. "
                "Return ONLY JSON with keys: domain (string), entities (list of {temp_id, entity_type, name, latitude, longitude, source_ref, attributes}), "
                "relationships (list of {src_temp_id, dst_temp_id, rel_type, valid_from, confidence}). "
                "Allowed entity_type: person, vehicle, location, phone, organization, crime_event.\n\n"
                f"Document ({filename}):\n{raw_text[:6000]}"
            )
            resp = llm._call_gemini(prompt)
            match = re.search(r"\{.*\}", resp, re.DOTALL)
            if match:
                parsed = json.loads(match.group(0))
                if isinstance(parsed.get("entities"), list):
                    # The model's free-text domain ("Criminal Investigation")
                    # is not one of the routing domains the UI and authenticity
                    # checks key on; keep the deterministic one unless it is.
                    llm_domain = str(parsed.get("domain") or "").strip().lower()
                    if llm_domain not in KNOWN_DOMAINS:
                        llm_domain = domain
                    return llm_domain, {
                        "entities": parsed["entities"],
                        "relationships": parsed.get("relationships") or [],
                    }
        except Exception:
            pass

    return domain, _extract_from_text(raw_text, domain, filename)


def analyze_authenticity_and_links(
    db: Session,
    user: User,
    extracted: dict[str, Any],
    raw_text: str,
    target_case_id: int | None,
) -> tuple[float, list[dict[str, str]], list[dict[str, Any]]]:
    """Evaluate authenticity/consistency, raise flags, and discover common links to existing DB records."""
    flags: list[dict[str, str]] = []
    links_found: list[dict[str, Any]] = []
    score = 0.95

    entities = extracted.get("entities") or []
    if not entities:
        score -= 0.45
        flags.append({"severity": "high", "message": "No structured entities could be extracted from this file."})

    if len(raw_text.strip()) < 20:
        score -= 0.25
        flags.append({"severity": "high", "message": "Document content is nearly empty or unreadable."})

    # Check future dates
    today_str = date.today().isoformat()
    for rel in extracted.get("relationships") or []:
        vf = str(rel.get("valid_from") or "")
        if vf and vf > today_str:
            score -= 0.15
            flags.append({"severity": "medium", "message": f"Future relationship date detected ({vf})."})

    # Cross-check against existing visible entities for common links and conflicts
    stmt = select(Entity).where(Entity.is_deleted.is_(False))
    scope = entity_scope(user)
    if scope is not None:
        stmt = stmt.where(scope)
    existing = list(db.scalars(stmt).all())
    by_lower_name = {e.name.strip().lower(): e for e in existing}

    for item in entities:
        name = str(item.get("name") or "").strip()
        lower = name.lower()
        if lower in by_lower_name:
            match = by_lower_name[lower]
            links_found.append(
                {
                    "extracted_temp_id": item.get("temp_id"),
                    "extracted_name": name,
                    "existing_entity_id": match.id,
                    "existing_name": match.name,
                    "existing_type": match.entity_type,
                    "reason": f"Exact match with existing {match.entity_type} #{match.id} ({match.name})",
                }
            )
            if match.entity_type != item.get("entity_type"):
                score -= 0.15
                flags.append(
                    {
                        "severity": "medium",
                        "message": f"Type conflict for '{name}': extracted as {item.get('entity_type')} vs existing {match.entity_type} #{match.id}.",
                    }
                )
            else:
                flags.append(
                    {
                        "severity": "info",
                        "message": f"Common link found: '{name}' matches existing {match.entity_type} #{match.id}.",
                    }
                )

    if target_case_id is not None:
        links_found.append(
            {
                "extracted_temp_id": None,
                "extracted_name": "Attached Case File",
                "existing_entity_id": target_case_id,
                "existing_name": f"Case #{target_case_id}",
                "existing_type": "crime_event",
                "reason": f"Will be attached as evidence/missing file to Case #{target_case_id}",
            }
        )

    return round(max(0.05, min(1.0, score)), 2), flags, links_found
