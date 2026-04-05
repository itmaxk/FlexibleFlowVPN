"""FastAPI application assembly."""

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from app.api import backup, clients, deploy, health, monitor, profiles, routing, servers, settings, subscription
from app.database import init_db

STATIC_DIR = Path(__file__).parent / "static"


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    yield


app = FastAPI(title="Cascade VPN Manager", version="1.0.0", lifespan=lifespan)

# API routers
app.include_router(profiles.router)
app.include_router(servers.router)
app.include_router(routing.router)
app.include_router(deploy.router)
app.include_router(clients.router)
app.include_router(subscription.router)
app.include_router(monitor.router)
app.include_router(backup.router)
app.include_router(health.router)
app.include_router(settings.router)

# Static files (UI)
if STATIC_DIR.exists():
    app.mount("/", StaticFiles(directory=str(STATIC_DIR), html=True), name="static")
