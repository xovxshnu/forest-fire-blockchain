AI_INTEGRATION_VERSION = "phase2-step9-rf-v1"
import os
import uvicorn
import asyncio
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from app import config  # load_dotenv() so FRONTEND_ORIGIN is available
from app.db import close_db, connect_db
from app.routes import zones, alerts, blockchain, prevention, prediction, debug, monitoring, fires, ingest, firms, incidents, resources, citizen_reports, ethereum, confirmation, spread, geofence, sms, dispatch, road_risk, intelligence
from app.services.monitoring_service import monitoring_loop

app = FastAPI(
    
    title="Forest Fire Prediction & Prevention API",
    description="Backend API for real-time forest fire risk assessment and prevention monitoring.",
    version="1.0.0"
)

# CORS configuration
# Production origins come from FRONTEND_ORIGIN (exact HTTPS origin, no
# wildcard). Local development falls back to the Vite dev server.
# Supports comma-separated multiple origins for ngrok tunnel deployments.
_raw_origins = os.getenv("FRONTEND_ORIGIN", "http://localhost:5173").strip().rstrip("/")
FRONTEND_ORIGINS = [o.strip() for o in _raw_origins.split(",") if o.strip()]
app.add_middleware(
    CORSMiddleware,
    allow_origins=FRONTEND_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


monitoring_task = None

@app.on_event("startup")
async def startup_database() -> None:
    global monitoring_task
    await connect_db()
    # Production fail-safe: the monitoring loop is OFF unless explicitly
    # enabled. It must not start FIRMS ingestion or Ethereum broadcasts.
    monitoring_enabled = (os.getenv("ENABLE_MONITORING") or "").strip() == "1"
    if monitoring_enabled and monitoring_task is None:
        monitoring_task = asyncio.create_task(monitoring_loop(interval_seconds=60, once=False))


@app.on_event("shutdown")
async def shutdown_database() -> None:
    global monitoring_task
    if monitoring_task:
        monitoring_task.cancel()
        try:
            await monitoring_task
        except asyncio.CancelledError:
            pass
        monitoring_task = None
    await close_db()

# Register routes
app.include_router(zones.router)
app.include_router(alerts.router)
app.include_router(blockchain.router)
app.include_router(prevention.router)
app.include_router(prediction.router)
app.include_router(debug.router)
app.include_router(monitoring.router)
app.include_router(fires.router)
app.include_router(ingest.router)
app.include_router(firms.router)
app.include_router(incidents.router)
app.include_router(resources.router)
app.include_router(citizen_reports.router)
app.include_router(ethereum.router)
app.include_router(confirmation.router)
app.include_router(spread.router)
app.include_router(geofence.router)
app.include_router(sms.router)
app.include_router(dispatch.router)
app.include_router(road_risk.router)
app.include_router(intelligence.router)

@app.get("/")
async def root():
    return {"message": "Forest Fire API is running"}


@app.get("/health")
async def health():
    """Liveness probe for deployment.

    Reports application availability only. Optional services (FIRMS,
    blockchain, SMS, dispatch) are intentionally NOT contacted here, so a
    missing API key / dry-run gate never fails the check. No secrets exposed.
    """
    return {
        "status": "ok",
        "app": "forest-fire-api",
        "version": "1.0.0",
        "aiIntegration": AI_INTEGRATION_VERSION,
    }

if __name__ == "__main__":
    # Local convenience only (reload). Production hosts should use
    # backend/start.sh: uvicorn main:app --host 0.0.0.0 --port $PORT
    port = int(os.getenv("PORT", "8000"))
    uvicorn.run("main:app", host="0.0.0.0", port=port, reload=True)
