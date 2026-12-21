import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api import chaos, ingest, investigations, read, ws
from app.core.config import get_settings
from app.core.logging import configure_logging
from app.core.telemetry import configure_telemetry

settings = get_settings()
configure_logging(settings.log_level)
log = logging.getLogger("faultline")

app = FastAPI(title="FaultLine API", version="0.1.0")
configure_telemetry(settings, app)
app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origins, allow_methods=["*"], allow_headers=["*"])
app.include_router(read.router)
app.include_router(ingest.router)
app.include_router(chaos.router)
app.include_router(investigations.router)
app.include_router(ws.router)


@app.get("/health")
async def health() -> dict[str, str]:
    log.info("health check")
    return {"status": "ok"}
