"""FastAPI app: CORS, router mounts, and the health check."""

from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.database import ensure_schema, get_db
from app.routers import audit, auth, cases, entities, events, graph, ingest, map as map_router, patterns, query, resolution, stats


@asynccontextmanager
async def lifespan(_: FastAPI):
    try:
        ensure_schema()
    except SQLAlchemyError:
        pass
    yield


app = FastAPI(title="CrimeNet AI", version="0.1.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth.router)
app.include_router(audit.router)
app.include_router(cases.router)
app.include_router(entities.router)
app.include_router(events.router)
app.include_router(graph.router)
app.include_router(ingest.router)
app.include_router(map_router.router)
app.include_router(patterns.router)
app.include_router(query.router)
app.include_router(resolution.router)
app.include_router(stats.router)


@app.get("/api/health")
def health(db: Session = Depends(get_db)) -> dict[str, str]:
    """Liveness plus a real round trip to Postgres."""
    try:
        db.execute(text("SELECT 1"))
    except SQLAlchemyError as exc:
        raise HTTPException(status_code=503, detail=f"database unreachable: {exc}") from exc
    return {"status": "ok", "db": "connected"}
