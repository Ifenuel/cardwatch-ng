"""FastAPI app for CardWatch NG."""
from contextlib import asynccontextmanager
from pathlib import Path

import anyio.to_thread
from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from . import api, screens, visitor

BASE_DIR = Path(__file__).resolve().parent


@asynccontextmanager
async def lifespan(_app: FastAPI):
    # The authorisation path does blocking database work, so it runs in the
    # thread pool. The default limit of 40 is below the tested concurrency.
    anyio.to_thread.current_default_thread_limiter().total_tokens = 100
    yield


app = FastAPI(
    title="CardWatch NG",
    description="A mandate guard and a CBN dispute clock for Nigerian card payments.",
    version="2.0.0",
    lifespan=lifespan,
)

app.include_router(api.router)
app.include_router(screens.router)
app.include_router(visitor.router)
app.mount("/static", StaticFiles(directory=str(BASE_DIR / "static")), name="static")


@app.get("/healthz", include_in_schema=False)
def healthz():
    return {"status": "ok"}
