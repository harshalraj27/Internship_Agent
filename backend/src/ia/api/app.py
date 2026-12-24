"""FastAPI app. Local only: bound to 127.0.0.1, CORS limited to the dashboard origin,
and Host-header checking against DNS-rebinding (a web page re-pointing its own domain
at 127.0.0.1 to reach this API).
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from pydantic import BaseModel

from ia import __version__
from ia.core import doctor
from ia.core.config import Config, get_config
from ia.core.db import migration_status
from ia.core.models import utcnow


class Health(BaseModel):
    status: Literal["ok", "degraded"]
    version: str
    db_revision: str | None
    db_head: str | None
    time: datetime


class DoctorCheck(BaseModel):
    name: str
    status: Literal["OK", "WARN", "FAIL", "SKIP"]
    detail: str
    fix: str | None


def create_app(cfg: Config | None = None, gmail_factory=None) -> FastAPI:  # noqa: ANN001
    """`gmail_factory` (tests) replaces the real Gmail client: http -> Gmail-like object."""
    cfg = cfg or get_config()
    app = FastAPI(title="Internship Agent API", version=__version__)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])
    app.add_middleware(
        CORSMiddleware,
        allow_origins=cfg.api.allowed_origins,
        allow_methods=["GET", "POST", "PATCH"],
        allow_headers=["Content-Type"],
    )

    @app.get("/health", response_model=Health, operation_id="getHealth")
    def health() -> Health:
        current, head = migration_status(cfg)
        return Health(
            status="ok" if current == head else "degraded",
            version=__version__,
            db_revision=current,
            db_head=head,
            time=utcnow(),
        )

    @app.get("/doctor", response_model=list[DoctorCheck], operation_id="getDoctor")
    def run_doctor(online: bool = False) -> list[DoctorCheck]:
        return [DoctorCheck(**c.as_dict()) for c in doctor.run_all(cfg, online=online)]

    from ia.api.profile import make_router

    app.include_router(make_router(cfg))
    from ia.api.opportunities import make_router as make_opp_router

    app.include_router(make_opp_router(cfg))
    from ia.api.outreach import make_router as make_outreach_router

    app.include_router(make_outreach_router(cfg, gmail_factory))
    from ia.api.discovery import make_router as make_discovery_router

    app.include_router(make_discovery_router(cfg))
    from ia.api.reach import make_router as make_reach_router

    app.include_router(make_reach_router(cfg))
    from ia.api.applications import make_router as make_applications_router

    app.include_router(make_applications_router(cfg))
    return app
