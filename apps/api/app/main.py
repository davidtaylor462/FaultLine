import logging

from fastapi import FastAPI

from app.api import chaos, ingest, investigations, ws
from app.core.config import get_settings
from app.core.logging import configure_logging
from app.core.telemetry import configure_telemetry

settings = get_settings()
configure_logging(settings.log_level)
log = logging.getLogger("faultline")

app = FastAPI(title="FaultLine API", version="0.1.0")
configure_telemetry(settings, app)
app.include_router(ingest.router)
app.include_router(chaos.router)
app.include_router(investigations.router)
app.include_router(ws.router)


@app.get("/health")
async def health() -> dict[str, str]:
    log.info("health check")
    return {"status": "ok"}
