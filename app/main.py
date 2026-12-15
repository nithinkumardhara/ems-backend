from datetime import datetime, timezone
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from app.core.config import settings
from app.api.v1.router import api_router
from app.db.session import engine, create_tables_for_local_development
from app.db.base import Base
from app.db.seed import seed
import app.models  # noqa: F401 - register every ORM model with SQLAlchemy metadata

app = FastAPI(title=settings.app_name, version="1.0.0", description="EMS modular-monolith REST API")
app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origin_list, allow_credentials=True, allow_methods=["GET","POST","PUT","PATCH","DELETE"], allow_headers=["Authorization","Content-Type","Idempotency-Key"])
app.include_router(api_router, prefix=settings.api_v1_prefix)
@app.get("/health", tags=["Health"])
async def health():
    """Liveness endpoint. Database readiness should be checked by deployment probes separately."""
    return {"status": "ok", "service": settings.app_name, "timestamp": datetime.now(timezone.utc)}
@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception):
    # Do not leak SQL, credentials, tokens, or stack traces to API clients.
    return JSONResponse(status_code=500, content={"success": False, "message": "Internal server error", "data": None, "timestamp": datetime.now(timezone.utc).isoformat(), "statusCode": 500, "error": "INTERNAL_ERROR"})

@app.on_event("startup")
async def initialize_database():
    """Create the SQLAlchemy schema and seed baseline records on the first application start."""
    await create_tables_for_local_development()
    await seed(
        settings.bootstrap_admin_email or None,
        settings.bootstrap_admin_password or None,
    )

@app.on_event("shutdown")
async def shutdown():
    await engine.dispose()
