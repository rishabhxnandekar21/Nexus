# Nexus (CrimeNet AI) — 4-Pillar Academic Execution & Thesis Tracking Plan

| | |
|---|---|
| **Project** | Nexus / CrimeNet AI — Sovereign Human-in-the-Loop Crime Investigation & Case Management Platform |
| **Purpose** | Academic Minor / Major Project, Thesis Report, and Research Paper Reference |
| **Date** | 7 December 2026 |
| **Status** | Planning Baseline — Consolidated 4-Pillar Roadmap (No New Code Written Yet) |

---

## 1. Unifying Thesis Core: Sovereign Human-in-the-Loop Architecture

To keep the platform realistic for an academic capstone while delivering strong research novelty, every capability across **Data Intelligence**, **Discover AI**, **Case Board**, and **Detective AI** is built around one unifying principle:

> **Thesis Core Claim:** AI accelerates ingestion, cross-case pattern discovery, narrative reconstruction, and evidence-gap analysis, while **every state-changing decision remains strictly under human sovereignty**, enforced at the API/DB boundary and recorded in a zero-PII SHA-256 + Merkle EVM audit trail.

### The 4 Mandatory Human Sovereignty Gates

| Gate | Pillar | What AI / System Proposes | Mandatory Human Action | Audit & Provenance Record |
|---|---|---|---|---|
| **Gate 1: Ingest Staging** | Data Intelligence | File parsing, entity/edge extraction, authenticity score (`0.05–1.0`), conflict & common-link flags | Human edits fields, chooses `is_shared`, and clicks **Approve & Commit** or **Reject** | `ingest_jobs` + `ingest_committed` / `ingest_rejected` in `audit_log` + Merkle root |
| **Gate 2: Identity Merge** | Data Intelligence / ER | 5-signal person similarity (`>= 0.60`) with per-signal explanation *(already built)* | Admin reviews side-by-side and clicks **Confirm Merge** or **Reject** | `resolution_candidates` + `resolution_confirm` / `resolution_reject` in `audit_log` |
| **Gate 3: Discover Review** | Discover AI | Spatio-temporal clusters, trend spikes, cross-case probability links, Steiner root paths | Analyst clicks **Validate & Promote to Case Inquiry** or **Dismiss Finding** | `detected_patterns` status + validation/dismissal row in `audit_log` |
| **Gate 4: Case Leads & Closure** | Detective AI & Case Board | Reconstructed case narrative, detected evidence gaps, proposed next-step leads, closure readiness check | Investigator **Accepts / Dismisses** proposed leads into tasks; Supervisor **Signs Off Closure** | `case_tasks` (`proposed → open`) + `case_workflows` closure event in `audit_log` |

---

## 2. Current Baseline & Code Quality Audit (Observed on 7 Dec 2026)

### Live Environment Snapshot
- **Database (`crimenet-db`, PostgreSQL 16 on port `5433`):** 3 agencies (`CENTRAL_BUREAU`, `TELECOM`, `RTO`), 4 user accounts, **36 entities**, **32 relationships**, **143 audit rows** (`0` resolution candidates, `0` ingest jobs, `0` case files, `0` stored patterns).
- **Blockchain (`nexus-hardhat` on port `8545`):** `AuditRegistry.sol` deployed at `0x5FbDB2315678afecb367f032d93F642f64180aa3` (`deployed.json`).
- **Servers:** FastAPI backend (`8000`) and React + Vite frontend (`5173`).

### Module Readiness Summary

| Pillar | Est. Readiness | Already Implemented | Primary Gaps for Academic Prototype |
|---|---|---|---|
| **Data Intelligence** | ~45% | Staging pipeline (`ingest.py`, `IngestStudio.jsx`) for CSV/TSV/XLSX/JSON/PDF/TXT, authenticity score & flags, OpenSanctions/Indian review loaders | No live/simulated external source adapters; CSV rows don't infer edges; staging UI isn't editable before commit; no file SHA-256 digest; OCR/DOCX libs missing in `.venv` |
| **Case Board** | ~35% | `Cases.jsx` & `routers/cases.py` isolated 2-hop graph + Leaflet map + attached `case_files` list | Read-only inspector only; no intake-to-closure workflow states, Kanban board, case notes/diary, task checklists, or supervisor closure sign-off |
| **Discover AI** | ~55% | Spatial `DBSCAN` (10 km) + `(crime_type, city)` MO clustering (`patterns.py`), `what_if()`, `predict_links()`, `common_links()`, 5-signal `connect_probability()` (`analysis.py`), dashed edge styling (`GraphView.jsx`) | `DBSCAN` ignores timestamps; no trend/spike early-risk detector; `connect_probability()` lacks temporal & MO text similarity; no 2–5 entity Steiner root tracing; no predicted edges overlaid in graph; map ignores timeline slider |
| **Detective AI** | ~45% | `/api/query/nl` allow-listed filter query + offline cache, `/api/query/brief` 2-hop summary, `/api/query/chat` + `ChatbotDrawer.jsx` with entity citations | Single-turn only; `CaseFile.raw_text` uses `ILIKE` rather than ranked retrieval; no chronological narrative reconstruction, evidence-gap detector, or human-gated next-step proposals |

### Quality & Governance Issues to Fix First (Before New Features)
1. **Soft-delete (`is_deleted`) leak:** `Entity.is_deleted.is_(False)` is enforced in `graph.py`, `cases.py`, `map.py`, `patterns.py`, and `entities.py`, but omitted in `_run_filters()` (`routers/query.py`), `routers/stats.py`, and `_load_records()` (`resolution.py`).
2. **Ingest agency isolation leak:** `routers/ingest.py` hardcodes `is_shared=True` on every approved entity (automatically exposing agency records globally), and `reject_job()` lacks the agency ownership check enforced by `approve_job()`.
3. **Silent blockchain verification bypass:** `verify_anchor()` in `blockchain.py` catches RPC connection exceptions with `pass` and still returns `True` even if Hardhat is unreachable/restarted. Also `write_audit()` mutates rows `seq-4..seq-1` in place when sealing a 5-row Merkle batch, leaving 4 orphaned single-row txs.
4. **ER merge FK safety:** `resolution.confirm()` hard-deletes `entity_b` without checking/rewiring `CaseFile.case_entity_id` or `IngestJob.target_case_id`.
5. **Pattern row duplication:** Repeated calls to `/api/patterns/run` insert duplicate `DetectedPattern` snapshots without deduplication or review status.
6. **Manifest & test hygiene:** `requirements.txt` omits `pypdf`, `openpyxl`, `scikit-learn`, `web3`, `RapidFuzz`, and `jellyfish` (currently in `.venv` only); `tests/conftest.py` cleanup does not clear `CaseFile`, `IngestJob`, or `DetectedPattern`.

---

## 3. Phased Execution Plan (Weeks 1–5)

### Week 1 — Phase 1: Quality Hardening & Data Intelligence
**Goal:** Lock down security/audit correctness and build governed multi-source connectors with editable staging.

- **Part A — Pre-Build Governance & Quality Fixes**
  - [ ] Enforce `Entity.is_deleted.is_(False)` across `routers/query.py`, `routers/stats.py`, and `resolution.py`.
  - [ ] Remove hardcoded `is_shared=True` in `routers/ingest.py`; accept reviewer-controlled `is_shared` flags on approval and enforce agency scoping on `reject_job()`.
  - [ ] Update `verify_anchor()` / `verify_chain()` (`blockchain.py`, `audit.py`, `AuditLog.jsx`) to distinguish `on_chain_verified` vs. `rpc_unreachable` vs. `tampered` instead of silently passing on RPC failure.
  - [ ] Rewire or guard `CaseFile` and `IngestJob` references inside `resolution.confirm()`.
  - [ ] Sync `backend/requirements.txt` and update `tests/conftest.py` teardown order.

- **Part B — Data Intelligence (3 Adapters + Editable Staging)**
  - [ ] **Police FIR / Incident Adapter:** Enhanced JSON/CSV/PDF parser creating `crime_event`, `person`, `location`, and dated relationships (`suspect_in`, `present_at`).
  - [ ] **Government Registry Adapter (RTO / Vehicle):** Structured connector resolving vehicle plates and addresses into `vehicle` / `location` entities with `owns` / `registered_at` edges (fix `_extract_from_rows()` so CSV rows create relationships between columns).
  - [ ] **Approved External Source Adapter (Telecom CDR + OpenSanctions):** One-click sync in `IngestStudio.jsx` ingesting synthetic CDR call logs (`called` edges) and checking OpenSanctions watchlist overlaps.
  - [ ] **Editable Staging UI (`IngestStudio.jsx`):** Allow reviewers to edit extracted entity names/types, toggle `is_shared`, remove false extractions, and inspect `sha256` file digests stored in `CaseFile.metadata_json` before clicking **Approve & Commit**.

---

### Week 2 — Phase 2: Case Board (Intake-to-Closure Workspace)
**Goal:** Evolve `Cases.jsx` from a read-only subgraph view into an end-to-end investigation management board.

- **Backend Schema & API (`models.py`, `routers/cases.py`)**
  - [ ] Add `case_workflows` table (1-to-1 with `crime_event`): `stage` (`intake`, `triage`, `investigation`, `review`, `closed`), `priority` (`low`, `medium`, `high`, `critical`), `assigned_to` (FK `users`), `closure_summary`, `approved_by`, `closed_at`.
  - [ ] Add `case_tasks` table: `case_entity_id`, `title`, `rationale`, `status` (`proposed`, `open`, `completed`, `dismissed`), `source` (`human` | `detective_ai` | `discover_ai`), `approved_by`, `created_at`.
  - [ ] Add `case_notes` table: `case_entity_id`, `author_id`, `note_type` (`field_note`, `narrative`, `decision`), `content`, `created_at`.
  - [ ] Implement `POST /api/cases` (intake), `PATCH /api/cases/{id}/stage` (transition guards + **human/supervisor closure sign-off** written to `audit_log`), `/cases/{id}/tasks`, `/cases/{id}/notes`, and `GET /api/cases/{id}/dossier`.
- **Frontend Case Board (`Cases.jsx`)**
  - [ ] Add **Kanban Board View** (5 columns: `Intake → Triage → Investigation → Review → Closed`) with priority badges and search/agency filters.
  - [ ] Upgrade **Case Workspace View**: retain the isolated Graph + Map and add tabs for **Evidence Files (with SHA-256 digests)**, **Case Diary / Notes**, **Tasks & Proposed Leads**, and **Stage Transition / Closure Gate**.

---

### Week 3 — Phase 3: Discover AI (Trends, Spatio-Temporal Patterns & Hidden Links)
**Goal:** Surface emerging crime trends, spatio-temporal clusters, and cross-case hidden bridges while preserving strict non-accusatory guardrails and human review.

- **Ethical Guardrail:** Discover AI analyzes *incidents, locations, trends, and structural graph gaps* only—never individual criminality scores.
- **Backend Intelligence (`patterns.py`, `analysis.py`, `routers/patterns.py`, `routers/graph.py`)**
  - [ ] **Spatio-Temporal Clustering (ST-DBSCAN):** Upgrade `patterns.py` to require both Haversine spatial proximity ($\le 10\text{ km}$) and temporal proximity ($\Delta t \le 30\text{–}60\text{ days}$), plus deduplication and `status` (`unreviewed`, `validated`, `dismissed`) on `DetectedPattern`.
  - [ ] **Crime Trend & Emerging-Risk Spike Detector:** Compare recent time windows against historical baselines per `(crime_type, city)` using a transparent ratio / $z$-score rule ($z \ge 1.5$, min 3 incidents) to surface Early Risk Alerts.
  - [ ] **Multi-Signal `connect_probability()` Upgrade:** Add **temporal proximity** ($\Delta t$) and **TF-IDF MO/text similarity** (`scikit-learn`) alongside existing graph topology, Haversine distance, and `crime_type` match.
  - [ ] **Multi-Entity Root Tracing (`GET /api/graph/root-subgraph`):** Compute minimal connecting subgraph (Steiner-tree approximation / multi-pair shortest paths) for 2–5 selected entities/cases.
  - [ ] **Predicted Edges Overlay:** Optional `include_predicted=true` flag on `GET /api/graph` returning top Adamic-Adar suggestions with `predicted: true`.
- **Frontend Discover Experience (`ConnectAndPatterns.jsx`, `Dashboard.jsx`, `IncidentMap.jsx`)**
  - [ ] Add **Crime Trends & Emerging-Risk Strip** + clickable Pattern Cards that focus matching incidents on the Graph and Map.
  - [ ] Add **Human Discover Review Gate:** Each finding shows **Validate & Create Case Inquiry** (creates a `proposed` task on Case Board) or **Dismiss** (logged in `audit_log`).
  - [ ] Sync `IncidentMap.jsx` with the `Timeline` year slider and add toggleable hotspot boundary circles around validated DBSCAN centroids.

---

### Week 4 — Phase 4: Detective AI (Evidence Analysis, Narrative, Gaps & Next Steps)
**Goal:** Build a case-contextual investigative assistant that synthesizes evidence, flags gaps, and proposes next steps under human control—working both online (Gemini/Ollama) and offline (deterministic baseline).

- **Scoped Hybrid Retrieval (`routers/query.py`, `llm.py`)**
  - [ ] Assemble an agency-scoped **Case Evidence Context** combining the 2-hop graph, dated relationships, `case_notes`, `case_tasks`, `common_links()` / `predict_links()`, and `CaseFile.raw_text` chunks ranked via `scikit-learn` `TfidfVectorizer` cosine similarity (zero extra DB infrastructure needed).
- **Three Read/Propose-Only Endpoints**
  - [ ] `POST /api/cases/{id}/detective/reconstruct` — Chronological **Case Narrative Reconstruction** citing `[Entity #id]` and `[File: name]` strictly from retrieved case records.
  - [ ] `POST /api/cases/{id}/detective/analyze` — **Evidence Gap Detector** (missing coordinates, unlinked phones/suspects, missing statements, pending ER duplicates, low-authenticity staged files) + **Recommended Next Steps** saved as `case_tasks` with `status="proposed"`.
  - [ ] `POST /api/cases/{id}/detective/chat` — Multi-turn case Q&A with clickable Graph/Map citations (also integrated into `ChatbotDrawer.jsx` and the Case Workspace Detective AI tab).
- **Human Gate:** Investigators inspect citations and click **Accept Lead** (moves to active Case Tasks) or **Dismiss Lead**, audited in `audit_log`.

---

### Week 5 — Phase 5: Integration, Experiments & Thesis / PPT Artifacts
**Goal:** Run automated verification and produce reproducible quantitative results, tables, and charts for your thesis report and presentation.

- [ ] **End-to-End Test Suite:** Expand `pytest` + React lint/build covering all 4 human gates, agency isolation, soft-delete safety, Case Board transitions, ST-DBSCAN, and Detective AI grounding.
- [ ] **Thesis Experiment 1 — Agency Zero-Leak Matrix:** Measure node/edge visibility & `404` boundary enforcement across `CENTRAL_BUREAU`, `TELECOM`, `RTO`, and `admin` before and after controlled sharing.
- [ ] **Thesis Experiment 2 — Audit & Merkle EVM Benchmark:** Compare latency and gas cost of **single-row anchoring vs. 5-row Merkle batching** (`AuditRegistry.sol`), plus 100% row-tampering detection (`broken_at_seq`).
- [ ] **Thesis Experiment 3 — Discover AI Ablations:**
  - Spatial DBSCAN vs. Spatio-Temporal ST-DBSCAN (false-hotspot reduction across multi-year data).
  - Link-prediction Precision@k / AUC on held-out edges: Topological-only (Adamic-Adar) vs. Multi-Signal (Graph + Spatial + Temporal + TF-IDF MO).
- [ ] **Thesis Experiment 4 — Detective AI & Human-Gate Evaluation:** Measure **Citation Grounding Rate** (% of claims backed by real scoped DB IDs), **Evidence Gap Recall** on seeded incomplete cases (deterministic vs. LLM-assisted), and human review turnaround across all 4 gates.
- [ ] **Report & PPT Export:** Capture clean workspace screenshots (Split Graph+Map, Case Board Kanban, Editable Ingest Staging, Discover Hotspot/Probability view, Detective AI Gap/Lead proposals, Merkle Audit verification).
