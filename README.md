# NEXUS (CrimeNet AI)

**AI-powered criminal network analysis: multi-source ingestion, one agency-scoped graph,
human-confirmed entity resolution, pattern detection, a case-aware detective chatbot,
and a tamper-evident audit log anchored on a local blockchain.**

---

## The problem

Crime data lives in silos. A police FIR names a suspect, a telecom record shows one
number calling another, and a vehicle registry holds an owner and a plate. Each is
queried separately, so the connection that matters only surfaces if an investigator
happens to notice it by hand. Past two hops those connections are effectively
invisible, and in organised crime the indirect ones are the important ones.

## What it does

- **Unified graph.** People, phones, vehicles, locations, organisations and crime
  events from separate sources become one interactive network (Cytoscape), with a
  timeline slider that replays how it grew and a live incident map.
- **Dynamic ingestion.** Upload a document or connector file. The app extracts
  entities and links, scores its authenticity, and stages it for a **human approval**.
  Approved material becomes a case file and `evidence_in` links. Nothing is applied
  without approval.
- **Entity resolution.** Proposes "these two records are the same thing" with a score and
  the signals behind it (name similarity, shared phone, shared address, shared
  co-accused, and exact phone or vehicle identifiers across agencies). **A human always
  confirms. Nothing auto-merges.**
- **Agency-scoped visibility.** The same query returns a different graph depending on
  who is logged in.
- **Analysis.** Centrality and communities, shortest path, link probability, common
  links, what-if node removal, and link prediction. This is network-impact simulation
  and link prediction, not crime forecasting.
- **Pattern detection.** Spatial-temporal (DBSCAN) and modus-operandi clusters across
  incidents, reviewed by a human.
- **Case explorer and detective chatbot.** Case workflow (stages, tasks, notes), evidence
  files with integrity verification, a reconstructed timeline, gap and lead analysis, and
  a chat that answers from the case's own records and cites them. AI output is a
  hypothesis, never proof.
- **Natural-language query.** The LLM turns a question into structured filters and
  our code runs the query. The LLM never writes SQL.
- **Tamper-evident audit.** Every action is a row in a SHA-256 hash chain. Rows are
  batched five at a time into a Merkle tree whose root is anchored on a local
  Hardhat/EVM node. Verification reports the exact row where the chain breaks, and
  separately reports rows whose on-chain anchor is missing.
- **Live updates.** Server-sent events refresh the graph, cases and audit views.

## Stack

FastAPI, PostgreSQL 16, SQLAlchemy 2, NetworkX, PyJWT + bcrypt, web3 (Hardhat),
React 18 + Vite, Cytoscape.js, Tailwind v4, Gemini (optional, with an offline cache).

---

## Setup

Needs **Python 3.11+**, **Node 18+** and **Docker**.

### 1. Database and blockchain node

```bash
docker compose up -d postgres hardhat-node contract-deployer
```

This starts Postgres 16 on port **5433** (not 5432, which a native Windows PostgreSQL
often shadows), a Hardhat node on 8545, and deploys the `AuditRegistry` contract
(`blockchain/deployed.json`). If you only want the database:

```bash
docker compose up -d postgres
```

Without the node the app still runs: anchors are recorded as `local-evm-sim`. **The
Hardhat node is ephemeral.** Restarting it wipes on-chain anchors, and older rows then
show as `anchor_missing` (see *Audit fixes*).

### 2. Configuration

```bash
cp .env.example .env
```

Set a real `JWT_SECRET` (`python -c "import secrets; print(secrets.token_urlsafe(48))"`).
`LLM_API_KEY` may stay empty: the natural-language features fall back to
`app/demo_cache.json`. `BLOCKCHAIN_RPC_URL` defaults to `http://127.0.0.1:8545`.

### 3. Backend

```bash
cd backend
python -m venv .venv
.venv/Scripts/python.exe -m pip install -r requirements.txt     # Windows
# source .venv/bin/activate && pip install -r requirements.txt  # macOS / Linux
python bootstrap.py --reset      # tables, 3 agencies, 4 users, no demo entities
uvicorn app.main:app --reload
```

`bootstrap.py` replaces the old `seed.py`: it creates an empty database. Data arrives
through ingestion (the Ingest Studio page), the entity API, or the loaders in
`backend/scripts/` (`load_indian_cases.py`, `load_real_data.py`, and others).
`http://localhost:8000/api/health` should return `{"status":"ok","db":"connected"}`
and `/docs` lists every endpoint.

### 4. Frontend

```bash
cd frontend
npm install
npm run dev
```

Open `http://localhost:5173`.

### 5. Log in

The password is the username followed by `123`. These are local demo accounts.

| Username | Role | Agency |
|---|---|---|
| `admin` | admin | CENTRAL_BUREAU |
| `investigator` | investigator | CENTRAL_BUREAU |
| `telecom_officer` | investigator | TELECOM |
| `rto_officer` | investigator | RTO |

Admins see everything. Investigators see their own agency's entities and relationships
plus entities marked shared.

### Tests

```bash
cd backend && python -m pytest tests/ -q     # 74 pass, 1 skipped on the audit branch
cd frontend && npm run lint && npm run build
```

The backend tests run against the configured database, so point them at a dev
database.

---

## Architecture

```mermaid
flowchart TB
    FE["React + Vite :5173<br/>Dashboard, Cases, Ingest Studio, Resolution,<br/>Analysis, Audit Log, Stats, Chatbot drawer"]
    FE -->|"axios /api, Bearer JWT, SSE"| API
    subgraph API["FastAPI :8000"]
        R["routers: auth, audit, cases, entities, events, graph,<br/>ingest, map, patterns, query, resolution, stats"]
        L["graph, resolution, analysis, detective,<br/>patterns, ingest, llm, audit, blockchain"]
        R --> L
    end
    L --> PG[("PostgreSQL 16")]
    L -.-> NX[["NetworkX, rebuilt per request"]]
    L -.-> LLM["Gemini, optional"]
    L -.->|"Merkle roots"| HH[("Hardhat EVM node<br/>AuditRegistry.sol")]
```

- **Every data route is audited** through the `audited()` dependency, so a route cannot
  touch graph data without appending an audit row.
- **The graph is rebuilt per request** and scoped to the caller. Each edge keeps the
  direction and type of every stored relationship; the drawn graph is capped at 500 nodes
  but path, what-if, prediction and common-links analyses use the uncapped graph.
- **The LLM is outside the data path.** It returns filters or prose; our code runs the
  queries, and a refuted or withdrawn relationship (confidence 0) is excluded from both
  the graph and the AI's context.

## Audit fixes (December 2026 end-to-end audit)

A fictional multi-state robbery case was run through the real app in five stages.
Fixes, all on branch `audit/e2e-investigation-2026-12`:

- **Audit verify** no longer reports a false "chain broken at seq 1" after a ledger reset.
  Missing anchors are reported as `anchor_missing`; a missing anchor after the first
  verified one is still treated as tampering. One RPC per batch roughly halves verify time.
- **Relationships can be revised or withdrawn** (`PATCH /api/entities/relationships/{id}`,
  audited, reason required), and withdrawn links leave the graph and the AI context.
- **Edge direction and parallel relationships** are preserved in the graph, the canvas
  arrowheads and the AI context.
- Detective context keeps the most recent events and notes; NL queries no longer
  hard-code a date window; analysis uses the uncapped graph; the dashboard no longer
  sticks on loading during live-update bursts; exact phone and vehicle duplicates across
  agencies are proposed for review; evidence files can be verified against their stored
  hash (`GET /api/cases/{case_id}/files/{file_id}/verify`).

Known open items: ingest matches people by exact name only; the Stats and Audit pages
re-verify the whole chain on every load (about 6 s at 2,300 rows); the AI only weakly
picks up late corrections; extra relationships between the same two entities share one
line on the canvas.

---

## Data and ethics

**No real personal data.** Everything is synthetic or from public academic datasets.
India's DPDP Act is the legal context. The OpenSanctions sample files under
`backend/data/` are public lists, not case data. The system does **not** predict
crimes or individual criminality.

**Known trade-off:** the JWT lives in `localStorage`, which is XSS-vulnerable. It is an
accepted MVP decision; production would use an httpOnly refresh cookie.

## Team

Apostrophe: Rishabh Nandekar, Krish Ketankumar Shah.
Reference brief: Smart India Hackathon 2026, Problem Statement 26189.
