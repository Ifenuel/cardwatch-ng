"""FastAPI app for CardWatch NG."""
from contextlib import asynccontextmanager
from pathlib import Path

import anyio.to_thread
from urllib.parse import parse_qs

from fastapi import Depends, FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session
from sqlalchemy.exc import OperationalError, TimeoutError as PoolTimeoutError

from . import api, csrf, screens, traffic, visitor
from .db import get_db

BASE_DIR = Path(__file__).resolve().parent

BUSY = {
    "detail": "the service is busy right now, please send the request again",
    "meaning": "the database connection limit was reached, so nothing was charged",
}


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
app.include_router(screens.auth_router)
app.include_router(visitor.router)
app.include_router(traffic.router)
app.mount("/static", StaticFiles(directory=str(BASE_DIR / "static")), name="static")


@app.exception_handler(StarletteHTTPException)
def not_found(request: Request, exc: StarletteHTTPException):
    """An unknown address gets the plain page. The API keeps its JSON body."""
    if exc.status_code == 404 and not request.url.path.startswith(("/v1", "/static")):
        return screens.templates.TemplateResponse(
            request=request,
            name="not_found.html",
            context={"page": "desk", "case_id": None},
            status_code=404,
        )
    return JSONResponse({"detail": exc.detail}, status_code=exc.status_code, headers=exc.headers)


@app.exception_handler(PoolTimeoutError)
def busy_pool(_request: Request, _exc: Exception) -> JSONResponse:
    """No connection was free. Say so, with a status a client can retry."""
    return JSONResponse(status_code=503, content=BUSY, headers={"Retry-After": "1"})


@app.exception_handler(OperationalError)
def busy_database(_request: Request, _exc: Exception) -> JSONResponse:
    """The database refused a connection or dropped one mid request."""
    return JSONResponse(status_code=503, content=BUSY, headers={"Retry-After": "1"})


SECURITY_HEADERS = {
    "x-content-type-options": "nosniff",
    "x-frame-options": "DENY",
    "referrer-policy": "strict-origin-when-cross-origin",
    "permissions-policy": "geolocation=(), camera=(), microphone=(), payment=()",
    "cross-origin-opener-policy": "same-origin",
    "content-security-policy": (
        "default-src 'self'; script-src 'self'; style-src 'self'; font-src 'self'; img-src 'self' data:; connect-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'"
    ),
}


@app.middleware("http")
async def add_security_headers(request: Request, call_next):
    """Every answer carries the same protective headers, and the API speaks to this site only."""
    request.state.officer_email = ""
    request.state.bank_id = None
    if request.method == "POST" and request.headers.get("content-type", "").startswith(
        "application/x-www-form-urlencoded"
    ):
        body = await request.body()

        async def replay():
            return {"type": "http.request", "body": body, "more_body": False}

        request = Request(request.scope, receive=replay)
        given = (parse_qs(body.decode("utf-8", "replace")).get("csrf_token") or [""])[0]
        if not csrf.is_valid(request, given):
            return HTMLResponse(
                "<h1>This form cannot be used</h1><p>Open the page again and send it from there.</p>",
                status_code=403,
                headers=SECURITY_HEADERS,
            )
    response = await call_next(request)
    traffic.write(request, response.status_code)
    for name, value in SECURITY_HEADERS.items():
        response.headers.setdefault(name, value)
    if request.method == "POST":
        said = request.headers.get("origin") or request.headers.get("referer") or ""
        host = request.headers.get("host", "")
        if said and said.split("//")[-1].split("/")[0] != host:
            return JSONResponse(status_code=403, content={"detail": "This form came from another site."}, headers=SECURITY_HEADERS)
    origin = request.headers.get("origin")
    if origin:
        host = request.headers.get("host", "")
        if origin.split("//")[-1] == host:
            response.headers["access-control-allow-origin"] = origin
        else:
            if "access-control-allow-origin" in response.headers:
                del response.headers["access-control-allow-origin"]
    return response


@app.exception_handler(screens.SignInRequired)
def ask_for_sign_in(_request: Request, _exc: Exception):
    """A bank screen sends a stranger to the sign-in page."""
    return RedirectResponse("/login", status_code=303)


@app.get("/healthz", include_in_schema=False)
def healthz():
    return {"status": "ok"}


@app.get("/robots.txt", include_in_schema=False, response_class=PlainTextResponse)
def robots() -> str:
    """Let search engines in, and point them at the list of pages."""
    return "User-agent: *\nAllow: /\nSitemap: https://cardwatch-ng.vercel.app/sitemap.xml\n"


@app.get("/sitemap.xml", include_in_schema=False, response_class=PlainTextResponse)
def sitemap(db: Session = Depends(get_db)) -> str:
    """Every public page, so a search engine finds the whole site."""
    from .models import Case

    paths = ["/", "/desk", "/guard", "/cards", "/mycard", "/sandbox", "/try", "/audit", "/evidence", "/shadow", "/install"]
    paths += [f"/disputes/{case_id}" for case_id in db.scalars(select(Case.case_id)).all()]
    paths = sorted(set(paths))
    body = "".join(
        f"  <url><loc>https://cardwatch-ng.vercel.app{path}</loc></url>\n" for path in paths
    )
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
        f"{body}</urlset>\n"
    )
