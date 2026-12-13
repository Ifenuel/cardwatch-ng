"""FastAPI app for CardWatch."""
from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from . import api, dashboard

BASE_DIR = Path(__file__).resolve().parent

app = FastAPI(
    title="CardWatch NG",
    description="Card-not-present fraud detection and CBN dispute clock for the Nigerian market.",
    version="1.0.0",
)

app.include_router(api.router)
app.include_router(dashboard.router)
app.mount("/static", StaticFiles(directory=str(BASE_DIR / "static")), name="static")


@app.get("/healthz", include_in_schema=False)
def healthz():
    return {"status": "ok"}
