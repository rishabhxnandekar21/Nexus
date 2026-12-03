# Nexus (CrimeNet AI) v2.0 — Product Requirements Document

| | |
|---|---|
| **Product** | Nexus / CrimeNet AI — Dynamic Multi-Source Intelligence Platform |
| **Version** | 2.0 (Evolution from [PRD.md](file:///d:/Rish/Projects/Nexus/PRD.md) v1.0) |
| **Date** | 4 December 2026 |
| **Status** | Draft — Ready for Architecture & Sprint Planning |

---

## 1. Executive Summary & Problem Statement

In v1.0, Nexus proved core concepts—agency-scoped graph visibility, explainable human-confirmed entity resolution, and a SHA-256 audit chain—using a static, deterministic synthetic dataset (`seed.py`).

However, real investigative and incident-response workflows do not operate on static pre-fed data:
- **Data arrives continuously and in messy, heterogeneous formats** (CSVs, Excel sheets, JSON exports, PDF FIRs/accident reports, plain text notes, and scanned documents).
- **Cases are incomplete over time**—missing files, new witness statements, or follow-up incident reports arrive later and must automatically connect to existing cases and people.
- **Investigators need spatial, temporal, and probabilistic intelligence**, not just a static node-link diagram: *Where are incidents happening live? What is the probability two separate incidents are connected? What recurring patterns exist across accidents or crimes? Who are the common links between two suspects?*
- **Single-database hash chains are vulnerable to privileged insiders**; multi-agency trust requires **blockchain-anchored provenance**.

**Nexus v2.0** transforms the platform into a **dynamic, Palantir Gotham–inspired operational intelligence workspace** with universal AI-assisted data ingestion, live geospatial incident mapping, probabilistic link prediction, incident pattern recognition, a data-aware investigative chatbot, and blockchain-backed auditability.

---

## 2. Goals & Non-Goals

### Goals
| # | Goal |
|---|---|
| **G1** | **Dynamic Live Data:** Eliminate static pre-fed data dependency; support live creation, updates, and ingestion with real-time UI updates across Graph, Map, and Case views. |
| **G2** | **Universal Any-Format Ingestion:** Allow users to upload single records, missing case files, or bulk datasets in any common format (CSV, XLSX, JSON, PDF, TXT, Images/OCR), with AI auto-classification, extraction, and link discovery. |
| **G3** | **Live Geospatial Incident Mapping:** Render incidents and locations on an interactive live map with clustering, heatmaps, and synchronized Graph–Map selection. |
| **G4** | **Probabilistic "Connect the Dots" & Pattern Recognition:** Compute calibrated probabilities that two incidents or entities are connected, discover common links between people, and detect spatial-temporal/MO patterns in incidents and accidents. |
| **G5** | **Case-Centric & Person-Centric Exploration:** Isolate any single case to inspect all its linked people, evidence, files, timeline, and map points, or look up any person/entity across cases. |
| **G6** | **Data-Aware Investigative Chatbot:** Let investigators query cases, people, common links, patterns, and probabilities in natural language through a tool-calling AI assistant grounded strictly in live DB data. |
| **G7** | **Blockchain Provenance:** Anchor audit events and ingestion/merge proofs on a blockchain (with PII kept strictly off-chain). |
| **G8** | **Upgraded Gotham-Style UI:** Provide a cohesive multi-pane investigative workbench integrating Graph, Map, Timeline, Case Explorer, Upload Studio, Chatbot, and Audit Explorer. |

### Non-Goals & Ethical Guardrails
| # | Explicitly Not Doing |
|---|---|
| **N1** | **No Automated Accusations / Predictive Policing of Individuals:** The AI calculates *structural connection probabilities* and *incident/accident patterns* over recorded data—never "future criminality scores" for individuals. |
| **N2** | **No Auto-Merging Entities Without Human Confirmation:** High-probability entity matches still enter the human review queue before merging. |
| **N3** | **No PII Stored On-Chain:** Blockchain stores cryptographic hashes/Merkle roots and non-PII metadata only; all sensitive records remain off-chain in PostgreSQL (compliant with DPDP Act 2023 principles). |

---

## 3. User Roles & Agency Scoping

Preserves and extends v1.0 agency scoping (`entity_scope()` and `relationship_scope()`):

| Role | Capabilities | Visibility |
|---|---|---|
| **Investigator** | Upload case files, run searches, use AI chatbot, inspect map/graph, view link predictions & patterns | Own agency records + `is_shared` entities; own-agency relationships only |
| **Supervisor / Admin** | All Investigator capabilities + review/confirm Entity Resolution queue, inspect Blockchain Audit Explorer, manage agency sharing | All agencies (or cross-agency nodal scope) |

---

## 4. System Architecture Overview

```mermaid
flowchart TB
    subgraph UI["Upgraded Gotham-Style UI (React 18 + Vite + Tailwind)"]
        Upload["Upload & AI Ingestion Studio"]
        Work["Multi-Pane Workspace<br/>(Cytoscape Graph + Leaflet Map + Timeline)"]
        CaseView["Case & Person Explorer"]
        Chat["AI Analyst Chatbot Drawer"]
        AuditUI["Blockchain Audit Explorer"]
    end

    UI -->|"REST + SSE/WebSocket<br/>(JWT / httpOnly Cookie)"| API

    subgraph API["FastAPI Backend"]
        Ingest["Universal Ingestion & AI Classifier<br/>(Pandas, PyPDF, OCR, NER/LLM)"]
        Engine["Graph & ML Engine<br/>(NetworkX/Neo4j, Splink, XGBoost, DBSCAN)"]
        Agent["Tool-Calling AI Chatbot<br/>(Scoped DB + Vector RAG + Graph Tools)"]
        Chain["Blockchain Audit Service<br/>(web3.py / Hyperledger SDK)"]
    end

    Ingest --> DB[("PostgreSQL 16 + PostGIS + pgvector<br/>entities, relationships, cases, case_files,<br/>ingest_jobs, resolution_candidates, audit_log")]
    DB --> Engine
    DB --> Agent
    Chain -->|"Hashes / Merkle Roots Only"| BC[["EVM Smart Contract (Hardhat/Polygon)<br/>or Hyperledger Fabric"]]
```

---

## 5. Functional Requirements

### F1 — Universal Multi-Format Data Upload & AI Ingestion Studio (P0)
A dedicated dashboard where users can upload **any format**—a single record form, a missing file for an existing case, or a bulk dataset.

- **Supported Formats:**
  - Structured: `.csv`, `.xlsx`/`.xls`, `.json`, `.tsv`
  - Unstructured / Semi-structured: `.pdf`, `.txt`, `.docx`
  - Scanned Documents / Images: `.png`, `.jpg` (via OCR, e.g., Tesseract / PaddleOCR)
  - Single-Entry Form: Quick manual entry for a person, incident, vehicle, phone, or case note.
- **AI Ingestion, Authenticity Verification & Human Approval Pipeline (Staging → Approve → Commit):**
  1. **Format & Schema Detection:** Automatically identifies file type and classifies what the data represents (e.g., *Police FIR, Accident Report, Telecom CDR, Vehicle Registry, Witness Statement, Financial Ledger*).
  2. **Entity & Relationship Extraction:** Parses rows (structured) or runs NER/LLM extraction (unstructured) to extract `person`, `vehicle`, `phone`, `location` (with lat/lng geocoding), `organization`, and `crime_event` / `incident` records + dated relationships.
  3. **AI Authenticity Analysis & Anomaly Flagging:** Before any extracted data enters the live database, an AI verification step evaluates **how authentic and consistent** the extracted details are (`authenticity_score: 0–100%`) and raises explicit **Flags / Warnings** for:
     - *Internal inconsistencies* (e.g., impossible dates, mismatched ages/DOBs, conflicting locations).
     - *Cross-DB conflicts* (e.g., extracted phone or vehicle plate already owned by a different person in the DB).
     - *Missing critical fields* or *low OCR/extraction confidence*.
     - *Potential duplicate identities* (queued for Entity Resolution).
  4. **Usage & Common-Link Analysis ("How Can This Be Used?"):** Analyzes the staged extraction against existing DB records and reports:
     - Which **existing cases** it relates to (including attaching missing files to a target `case_id`).
     - **Common links** discovered (e.g., *"Phone +91-98xxx in this PDF matches Person #42 in Case FIR/2023/0077"*).
  5. **Mandatory Human Approval Gate:** All extracted entities, relationships, authenticity score, and flags are presented in a **Staging Review UI** (`pending_approval`). An investigator/supervisor can edit, dismiss/acknowledge flags, **Approve & Commit to DB**, or **Reject**. **Nothing is written to `entities` or `relationships` until human approval is granted.**
- **Acceptance Criteria:**
  - Uploading a CSV, JSON, PDF, or TXT file creates a `pending_approval` job in `ingest_jobs` **without** mutating `entities` or `relationships` yet.
  - The Staging Review UI displays detected data type, extracted entities/edges, AI authenticity score (`0–100%`), all raised flags/warnings, and proposed links to existing cases/people.
  - Clicking **Approve & Commit** writes the approved entities/relationships/case file into PostgreSQL, triggers live Graph/Map updates, and anchors the approval + ingestion hash on the blockchain.
  - Clicking **Reject** discards the staged payload and logs the rejection in the audit trail.

---

### F2 — Dynamic Live Data & Real-Time Synchronization (P0)
No static pre-fed `seed.py` dependency for normal operation.

- **Capabilities:**
  - Full CRUD APIs for cases, entities, relationships, and case files (`POST`, `PATCH`, `DELETE` soft-delete with audit trail).
  - Live change propagation via **Server-Sent Events (SSE) or WebSockets** (`/api/events/stream`) so when data is uploaded or edited, open Graph, Map, Case, and Stats views refresh automatically or show a live update banner.
  - Data change indicators ("Recently Added / Updated" badges and timeline markers).
- **Acceptance Criteria:**
  - Starting with an empty database and uploading a file immediately populates the Graph, Live Map, Case Explorer, and Stats without restarting servers or running seed scripts.
  - Editing an entity or confirming a resolution merge updates connected views within 2 seconds.

---

### F3 — Live Geospatial Incident Mapping (P0)
An interactive map showing where incidents, accidents, and linked locations occur in real time.

- **Capabilities:**
  - Built with **Leaflet / React-Leaflet** (or Mapbox/MapLibre) using OpenStreetMap tiles.
  - **Live Incident Pins:** Colour/icon-coded by incident/crime/accident type and severity.
  - **Clustering & Heatmap Layer:** Toggleable density heatmap for high-frequency zones.
  - **Graph ↔ Map Synchronization:** Clicking an incident pin on the map highlights the corresponding node in the Cytoscape graph and opens its case/entity panel (and vice versa).
  - **Temporal Sync:** Respects the 2019–2026+ timeline slider so investigators can watch incident hotspots shift over time.
- **Acceptance Criteria:**
  - Any uploaded record with coordinates or an address (geocoded to `lat`/`lng`) appears live on the map.
  - Filtering by case, date range, or agency updates both the map and graph simultaneously.

---

### F4 — Case-Centric Investigation & Person/Entity Lookup (P0)
Dedicated views to isolate a single case or inspect any person/entity across all cases.

- **Case Explorer (`/cases` and `/cases/:id`):**
  - Lists all cases (`crime_event` / `case` records) with status, date, agency, linked entity count, and attached files.
  - **Single-Case Isolation:** Selecting a case renders *only* that case’s subgraph, map pins, timeline, uploaded files, and AI-identified "missing information / suggested leads".
  - **Attach Missing File:** Direct button inside a case view to upload a missing report/CSV/PDF directly into that case.
- **Person / Entity Dossier:**
  - Search by name, alias, phone, plate, or case ref.
  - Shows all attributes, cross-case appearances, timeline of relationships, and common-link shortcuts.
- **Acceptance Criteria:**
  - Selecting any case isolates its network, files, and map locations in one view.
  - Uploading a missing file inside a case immediately links extracted entities to that case.

---

### F5 — Common-Link Discovery & Root Connection Engine (P0)
Given two or more people, incidents, or entities, automatically trace how they are connected.

- **Capabilities:**
  - **Pairwise Common Links:** `GET /api/graph/common-links?a={id}&b={id}` returns all shared 1-hop and 2-hop neighbours (shared phones, vehicles, locations, organizations, co-accused) plus shortest paths.
  - **Multi-Entity Root Tracing (Steiner Tree / Connecting Subgraph):** Given 2–5 selected entities or incidents, computes the minimum connecting subgraph showing the "root" intermediary linking them.
  - All computations strictly obey caller agency scoping.
- **Acceptance Criteria:**
  - Selecting two people displays their direct shared links, multi-hop shortest paths, and highlights the connecting subgraph on the Graph and Map.

---

### F6 — Probabilistic Link Prediction ("Connecting the Dots") (P1)
Quantifies the probability that two separate incidents or entities are connected—even if no explicit link exists in the database yet.

- **Capabilities:**
  - **Incident-to-Incident Connection Probability:** Given two incidents `A` and `B`, computes a calibrated probability $P(\text{Connected}) \in [0\%, 100\%]$ based on:
    - Shared or similar entities (phonetic/fuzzy name match, shared phone/vehicle)
    - Spatial proximity (Haversine distance between incident coordinates)
    - Temporal proximity (time delta between incidents)
    - Modus Operandi / attribute similarity (embedding cosine similarity)
    - Graph topology (Adamic-Adar, Jaccard, shortest path, Node2Vec similarity)
  - **Entity-to-Entity Link Prediction:** Upgraded from stubbed `routers/graph.py` to real ML/topological scoring (`XGBoost` / `scikit-learn` calibrated classifier + `analysis.py`), returning top-k predicted links with **human-readable factor breakdown** (e.g., *"74% probability: same vehicle model, 2.1 km apart, 1 shared intermediary"*).
  - Predicted links render as **dashed edges** with probability labels on the Graph.
- **Acceptance Criteria:**
  - Selecting any two incidents returns a connection probability and an itemized explanation of every contributing signal.
  - `POST /api/graph/whatif` and `GET /api/graph/predict` operate on live database entities (zero hardcoded stubs).

---

### F7 — Incident & Accident Pattern Recognition Engine (P1)
Analyzes historical and newly uploaded incidents/accidents to surface recurring patterns and anomalies.

- **Capabilities:**
  - **Spatial-Temporal Hotspot Detection:** Uses **DBSCAN / HDBSCAN** over `(lat, lng, timestamp)` to detect recurring accident zones or crime clusters.
  - **Signature / Modus Operandi Clustering:** Groups incidents sharing similar attributes (e.g., time-of-day window, vehicle type, road/junction type, crime method) and surfaces **Pattern Cards** (e.g., *"4 accidents at NH-48 Junction between 22:00–01:00 involving heavy vehicles"*).
  - **Anomaly Alerts:** Flags sudden spikes in incident frequency or unusual cross-agency entity overlaps.
- **Acceptance Criteria:**
  - Pattern Recognition panel lists detected clusters with affected incident IDs, time/location summaries, and a button to highlight all cluster incidents on the Map and Graph.

---

### F8 — Data-Aware Investigative AI Chatbot (P0)
A conversational AI assistant where investigators can search data, ask about cases/people, and trigger analyses.

- **Architecture (Tool-Calling + Vector RAG + Scoped SQL/Graph):**
  - The LLM **never writes raw SQL** and **never bypasses agency scoping**.
  - Equipped with verified read-only tools:
    1. `search_cases_and_entities(query, filters)`
    2. `get_case_dossier(case_id)` & `get_person_profile(entity_id)`
    3. `find_common_links(entity_a, entity_b)`
    4. `predict_incident_connection(incident_a, incident_b)`
    5. `get_detected_patterns(topic_or_area)`
    6. `search_uploaded_documents(semantic_query)` (via `pgvector` over uploaded PDFs/notes)
  - **Interactive Citations:** Responses include clickable `[Case #12]` or `[Person: Ramesh Patel]` chips that focus the Graph and Map on those exact records.
  - **Graceful Degradation:** If no external LLM API key is configured, falls back to local deterministic tool execution + structured summary templates (or local Ollama model).
- **Acceptance Criteria:**
  - Asking *"Show me everything about Case FIR/2024/019 and who connects Person A to Person B"* executes the scoped tools, returns a factual, cited answer, and offers a one-click button to highlight the result on the Graph/Map.

---

### F9 — Blockchain-Backed Tamper-Evident Audit & Provenance (P0)
Upgrades the v1.0 SHA-256 hash chain to an immutable, verifiable blockchain layer.

- **Architecture:**
  - **Off-Chain:** Full `audit_log` rows and entity/case data remain in PostgreSQL.
  - **On-Chain (Phase 1 — EVM Smart Contract `AuditRegistry.sol` on Local Hardhat / Polygon Amoy):**
    - Records `recordAuditAnchor(bytes32 merkleRootOrHash, string agencyCode, string actionType, uint256 timestamp)` for critical actions (data upload/ingestion, case file attachment, ER merge/reject, query/export).
    - `audit_log` stores `tx_hash` and `block_number` alongside `hash`.
  - **Phase 2 (Enterprise):** Migrate to **Hyperledger Fabric** consortium peers per agency.
- **Verification UI:**
  - `GET /api/audit/verify` checks both PostgreSQL hash integrity **and** on-chain smart-contract confirmation, flagging any discrepancy at the exact `seq` or `tx_hash`.
- **Acceptance Criteria:**
  - Uploading a file, confirming a merge, or modifying a record emits a verifiable blockchain transaction (`tx_hash`).
  - Tampering with any PostgreSQL `audit_log` row is immediately caught by comparing against the on-chain anchor.

---

### F10 — Upgraded Gotham-Style Multi-Pane UI (P0)
A unified dark-mode investigative workbench built on React 18 + Vite + Tailwind v4:
1. **Workspace (`/`)**: Split/toggleable **Cytoscape Graph** + **Live Incident Map**, synchronized with a **Timeline Slider**, **Case/Agency Filter Bar**, and **Entity/Case Inspector Side Panel**.
2. **Upload & AI Studio (`/ingest`)**: Drag-and-drop multi-format uploader + single-record form + live AI extraction preview ("Detected Type → Extracted Entities → Common Links Found → Commit to DB").
3. **Case Explorer (`/cases`)**: Case list, single-case isolation view, attached files, missing-file upload, and linked people.
4. **Link & Pattern Lab (`/analysis`)**: Two-incident probability calculator, Common-Link finder, What-If disruption simulator, and Pattern Recognition cards.
5. **AI Chatbot Drawer**: Accessible from every screen; streams tool-backed answers with clickable Graph/Map citations.
6. **Resolution Queue (`/resolution`)**: Side-by-side probabilistic match review with SHAP/signal breakdown.
7. **Blockchain Audit Explorer (`/audit`)**: Live audit stream with `tx_hash` badges and one-click on-chain verification.

---

## 6. Data Model Extensions (Building on `models.py`)

Extend the existing 6 tables in [models.py](file:///d:/Rish/Projects/Nexus/backend/app/models.py) without breaking agency scoping:

| Table | Additions / New Tables |
|---|---|
| `entities` | Add `latitude: Float | None`, `longitude: Float | None`, `updated_at: DateTime`, `is_deleted: Boolean` |
| `relationships` | Add `weight: Float` (default `1.0`), `evidence_count: Int` (preserve multiplicity instead of collapsing) |
| `case_files` *(new)* | `id`, `case_entity_id` (FK → `entities.id`), `filename`, `file_type`, `storage_path`, `raw_text`, `embedding` (`pgvector`), `uploaded_by`, `agency_id`, `created_at` |
| `ingest_jobs` *(new)* | `id`, `filename`, `detected_format`, `detected_domain`, `status` (`pending_approval`/`approved`/`rejected`), `authenticity_score`, `flags` (JSONB), `staged_payload` (JSONB), `links_found` (JSONB), `target_case_id`, `created_by`, `reviewed_by`, `reviewed_at`, `created_at` |
| `detected_patterns` *(new)* | `id`, `pattern_type` (spatial/temporal/MO), `title`, `description`, `confidence`, `entity_ids` (JSONB), `centroid_lat`, `centroid_lng`, `detected_at` |
| `audit_log` | Add `tx_hash: String(66) | None`, `block_number: Int | None`, `chain_network: String(30) | None` |

---

## 7. Non-Functional Requirements

| Area | Requirement |
|---|---|
| **Real-Time Latency** | Graph/Map queries < 1.5 s; CSV/JSON ingestion (< 1,000 rows) < 5 s; PDF/OCR extraction < 12 s; Chatbot tool response < 5 s. |
| **Security & Privacy** | Agency-scoped queries enforced at the SQL predicate layer (`entity_scope`, `relationship_scope`). Move JWT to `httpOnly` cookies for production. Zero PII on-chain. |
| **Explainability** | Every link probability, entity match, and pattern cluster must output human-readable contributing factors and source `case_id` / `source_ref` citations. |
| **Resilience** | Offline-capable local mode (Hardhat local blockchain + Ollama/deterministic fallback when external LLM API is unavailable). |

---

## 8. Sprint Execution Plan (Building on Existing `Nexus` Codebase)

Each sprint builds directly on top of the existing `backend/app/` and `frontend/src/` modules so the app remains runnable after every sprint.

### Sprint 1 — Fix Existing Stubs, Dynamic CRUD & Live Event Stream (Weeks 1–2)
**Goal:** Eliminate static-only assumptions, fix the broken `whatif`/`predict` endpoints, and enable real-time data updates.
- **Backend Tasks:**
  - Wire `analysis.what_if()` and `analysis.predict_links()` into `POST /api/graph/whatif` and `GET /api/graph/predict` in [routers/graph.py](file:///d:/Rish/Projects/Nexus/backend/app/routers/graph.py) (removing hardcoded `_ENTITIES` / `_RELATIONSHIPS`).
  - Add `latitude`, `longitude`, `updated_at`, `is_deleted` to `Entity` and `weight`, `evidence_count` to `Relationship` in [models.py](file:///d:/Rish/Projects/Nexus/backend/app/models.py).
  - Add `PATCH /api/entities/{id}`, `DELETE /api/entities/{id}` (soft delete), `POST /api/relationships` in [routers/entities.py](file:///d:/Rish/Projects/Nexus/backend/app/routers/entities.py).
  - Add SSE endpoint `GET /api/events/stream` broadcasting entity/relationship/case changes.
- **Frontend Tasks:**
  - Render `predicted: true` dashed edges in [GraphView.jsx](file:///d:/Rish/Projects/Nexus/frontend/src/components/GraphView.jsx).
  - Subscribe to `/api/events/stream` in [Dashboard.jsx](file:///d:/Rish/Projects/Nexus/frontend/src/pages/Dashboard.jsx) for live graph refresh.
- **Exit Criteria:** Creating/editing an entity updates open browser views live; `whatif` and `predict` work on live DB records.

### Sprint 2 — Live Incident Map & Case Explorer (Weeks 2–3)
**Goal:** Geospatial incident mapping and single-case isolation.
- **Backend Tasks:**
  - Add `case_files` table in [models.py](file:///d:/Rish/Projects/Nexus/backend/app/models.py) and `routers/cases.py` (`GET /api/cases`, `GET /api/cases/{id}` isolated subgraph + files + map points).
  - Add `GET /api/map/incidents` returning scoped geospatial GeoJSON features filtered by date range and case.
- **Frontend Tasks:**
  - Install `leaflet` + `react-leaflet` and build `IncidentMap.jsx` with clustering, heatmap toggle, and bidirectional Graph ↔ Map node selection.
  - Build `Cases.jsx` (`/cases` and `/cases/:id`) for single-case isolation and entity/person dossier inspection.
- **Exit Criteria:** Incidents render on the live map synced with the timeline slider; selecting a case isolates its graph, map pins, and files.

### Sprint 3 — Universal Any-Format Upload, AI Authenticity Gate & Human Approval (Weeks 4–5)
**Goal:** Upload any format (PDF/TXT/CSV/XLSX/JSON/Image), extract + score authenticity + flag anomalies, require human approval, then commit to DB.
- **Backend Tasks:**
  - Add `ingest_jobs` table in [models.py](file:///d:/Rish/Projects/Nexus/backend/app/models.py).
  - Build `app/ingest.py` supporting `pandas`/`openpyxl` (CSV/XLSX/JSON), `pypdf`/`python-docx` (PDF/DOCX), and `pytesseract` (scanned images), plus Gemini/LLM structured extraction + offline regex/heuristic fallback.
  - Build **AI Authenticity & Flagging Engine** (`score_authenticity()`): checks date/location plausibility, cross-DB attribute conflicts, missing fields, and common links to existing cases/people, saving results to `ingest_jobs` (`status="pending_approval"`).
  - Build `routers/ingest.py`: `POST /api/ingest/stage`, `GET /api/ingest/jobs`, `POST /api/ingest/{id}/approve` (commits entities/relationships/case_files to DB + emits SSE event), `POST /api/ingest/{id}/reject`.
- **Frontend Tasks:**
  - Build `IngestStudio.jsx` (`/ingest`): drag-and-drop multi-format uploader + single-record form + missing-case-file attachment + **Human Approval Review Panel** displaying extracted entities, authenticity score (`0–100%`), flagged warnings, and common links before DB commit.
- **Exit Criteria:** Uploading an unstructured PDF/TXT stages extracted data with authenticity score and flags; DB remains unchanged until human clicks **Approve & Commit**.

### Sprint 4 — Common Links, Incident Probability, Pattern Recognition & AI Chatbot (Weeks 6–7)
**Goal:** "Connect the dots" intelligence and conversational search.
- **Backend Tasks:**
  - Add `GET /api/graph/common-links` and Steiner-tree root connection in [analysis.py](file:///d:/Rish/Projects/Nexus/backend/app/analysis.py).
  - Build **Incident-to-Incident Connection Probability** (`POST /api/graph/connect-probability`) combining shared entities, Haversine distance, time delta, and topological features (`scikit-learn` / `xgboost` calibrated probability + explanation).
  - Build **Pattern Recognition** (`app/patterns.py` using `scikit-learn` DBSCAN over `(lat, lng, timestamp)` + attribute signature grouping, stored in `detected_patterns`).
  - Upgrade [llm.py](file:///d:/Rish/Projects/Nexus/backend/app/llm.py) & [routers/query.py](file:///d:/Rish/Projects/Nexus/backend/app/routers/query.py) to a **Tool-Calling AI Chatbot** (`POST /api/query/chat`) with `pgvector` document search and scoped graph tools.
- **Frontend Tasks:**
  - Upgrade [AnalysisPanel.jsx](file:///d:/Rish/Projects/Nexus/frontend/src/components/AnalysisPanel.jsx) with Two-Incident Probability Calculator, Common-Link Finder, and Pattern Cards.
  - Build persistent `ChatbotDrawer.jsx` with clickable `[Case]` / `[Person]` citations that highlight nodes on Graph & Map.
- **Exit Criteria:** Two incidents return a calibrated `%` connection probability with reasons; DBSCAN detects spatial-temporal clusters; Chatbot answers case/person queries with live DB citations.

### Sprint 5 — Blockchain Audit Anchoring, UI Polish & Verification (Week 8)
**Goal:** Immutable blockchain provenance and full Gotham-style workspace integration.
- **Backend & Blockchain Tasks:**
  - Create `blockchain/AuditRegistry.sol` and deploy to local **Hardhat** node (or Polygon Amoy testnet).
  - Integrate `web3.py` in [audit.py](file:///d:/Rish/Projects/Nexus/backend/app/audit.py) to anchor `ingest_approve`, `resolution_confirm`, and critical audit hashes on-chain (`tx_hash`, `block_number` stored in `audit_log`).
  - Update `GET /api/audit/verify` in [routers/audit.py](file:///d:/Rish/Projects/Nexus/backend/app/routers/audit.py) to cross-check PostgreSQL hashes against the smart contract.
- **Frontend & QA Tasks:**
  - Update [AuditLog.jsx](file:///d:/Rish/Projects/Nexus/frontend/src/pages/AuditLog.jsx) with `tx_hash` badges and on-chain verification status.
  - Polish multi-pane Gotham layout in [App.jsx](file:///d:/Rish/Projects/Nexus/frontend/src/App.jsx) and run full `pytest` + `npm run build` verification.
- **Exit Criteria:** Every approved ingestion and merge has a verified `tx_hash`; tampering with PostgreSQL `audit_log` fails on-chain verification.

---

## 9. Success Criteria (Demo Verification)

1. **Dynamic Live Data:** Starting from an empty DB, uploading a CSV and a PDF FIR dynamically populates the Graph, Live Map, and Case Explorer in real time—editing or adding a missing case file updates all views immediately.
2. **Any-Format AI Analysis:** Uploading an unstructured PDF/TXT report automatically classifies it, extracts people/locations/incidents, links them to an existing case, and flags common links with existing people.
3. **Live Incident Mapping:** Incidents appear as interactive pins on the map; clicking a pin highlights the case/person in the Graph and syncs with the timeline slider.
4. **Probabilities & Pattern Recognition:** Selecting two separate incidents outputs a calibrated connection probability with reasons; Pattern Recognition surfaces at least one spatial-temporal or MO cluster.
5. **Case Isolation & AI Chatbot:** Isolating a single case displays only its network, map points, and files; asking the chatbot about a case, person, or common link returns a cited answer grounded in live DB records.
6. **Blockchain Verification:** Every upload, merge, and edit produces an on-chain `tx_hash`; tampering with a row in PostgreSQL is detected and flagged against the blockchain anchor.
