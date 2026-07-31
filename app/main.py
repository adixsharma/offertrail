"""FastAPI application: routes, static files, and the daily scout schedule.

Start it with `python offertrail.py start`, which runs this app together with
the in-process scheduler that fills the Suggested board each morning.
"""

import asyncio
import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from app.database import Base, engine
from app.migrate import ensure_schema
from app.routers import api, web
from app.services import scheduler

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
    datefmt="%H:%M:%S",
)

# Alembic owns schema migrations; create_all covers fresh local databases so
# the app works with zero setup. ensure_schema ALTERs SQLite for new columns
# on databases created before those columns existed.
Base.metadata.create_all(bind=engine)
ensure_schema()


@asynccontextmanager
async def lifespan(app: FastAPI):
    scheduler.start_scheduler()
    # Fire-and-forget: a missed scout shouldn't delay the server binding.
    catch_up = asyncio.create_task(scheduler.catch_up_if_missed())
    try:
        yield
    finally:
        catch_up.cancel()
        scheduler.shutdown_scheduler()


app = FastAPI(
    title="OfferTrail",
    description="Local-first job-hunt pipeline: suggested job board, application "
    "CRM, stage state machine, follow-ups, and an Ollama-powered JD fit analyzer.",
    version="0.3.0",
    lifespan=lifespan,
)

app.mount(
    "/static",
    StaticFiles(directory=str(Path(__file__).resolve().parent / "static")),
    name="static",
)
app.include_router(api.router)
app.include_router(web.router)
