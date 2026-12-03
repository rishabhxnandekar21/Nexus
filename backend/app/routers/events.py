"""SSE endpoint for real-time Graph/Map/Case synchronization."""

from fastapi import APIRouter
from fastapi.responses import StreamingResponse

from app.events import bus

router = APIRouter(prefix="/api/events", tags=["events"])


@router.get("/stream")
async def event_stream() -> StreamingResponse:
    """Server-Sent Events stream notifying clients when entities/cases/ingestions change."""
    q = bus.subscribe()
    return StreamingResponse(
        bus.stream(q),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
