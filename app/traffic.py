"""Who visits, which pages they open, and which calls were refused.

One row per request, reduced to what a dashboard needs. No cookie is set,
no address is stored, no card number or key ever reaches this table. A
visitor is a daily hash of the address and the browser string, so the same
person is one visitor today and a different hash tomorrow.
"""
from __future__ import annotations

import hashlib
import secrets
from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .config import get_settings
from .db import get_db, get_session_factory
from .models import PageView, ApiKey, DecisionLog
from .security import COOKIE_NAME, session_is_valid
from .timeutil import utcnow

router = APIRouter(include_in_schema=False)

SKIP_PREFIXES = ("/static", "/traffic", "/favicon", "/robots.txt", "/sitemap.xml")
SECURITY_STATUSES = (401, 403, 429)


def visitor_hash(request: Request) -> str:
    settings = get_settings()
    address = request.client.host if request.client else ""
    agent = request.headers.get("user-agent", "")
    day = utcnow().date().isoformat()
    raw = f"{address}|{agent}|{day}|{settings.secret_key}"
    return hashlib.sha256(raw.encode()).hexdigest()[:32]


def device_of(agent: str) -> str:
    text = (agent or "").lower()
    if "bot" in text or "crawler" in text or "spider" in text:
        return "bot"
    if "ipad" in text or "tablet" in text:
        return "tablet"
    if "mobi" in text or "iphone" in text or "android" in text:
        return "phone"
    return "desktop"


def write(request: Request, status: int) -> None:
    """Called after the answer is on its way. A failure here never reaches the visitor."""
    path = request.url.path
    if path.startswith(SKIP_PREFIXES):
        return
    kind = "api" if path.startswith("/v1") else "page"
    referrer = request.headers.get("referer") or ""
    host = None
    if referrer:
        host = referrer.split("//")[-1].split("/")[0].lower()[:120]
        own = request.headers.get("host", "").lower()
        if host == own:
            host = None
    country = (request.headers.get("x-vercel-ip-country") or "")[:4] or None
    row = PageView(
        path=path[:200],
        method=request.method[:8],
        status=status,
        kind=kind,
        referrer_host=host,
        country=country,
        device=device_of(request.headers.get("user-agent", "")),
        visitor=visitor_hash(request),
    )
    try:
        factory = get_session_factory()
        with factory() as db:
            db.add(row)
            db.commit()
    except Exception:
        return


def _count(db: Session, since) -> int:
    return db.scalar(select(func.count(PageView.id)).where(PageView.at >= since)) or 0


def _unique(db: Session, since) -> int:
    return db.scalar(select(func.count(func.distinct(PageView.visitor))).where(PageView.at >= since)) or 0


@router.get("/traffic", response_class=HTMLResponse)
def traffic(request: Request, db: Session = Depends(get_db)):
    settings = get_settings()
    if settings.traffic_key:
        # The page exists only for a link that carries the key. Anything else
        # gets the same answer an unknown address gets.
        if not secrets.compare_digest(request.query_params.get("key", ""), settings.traffic_key):
            raise HTTPException(status_code=404, detail="not found")
    elif not settings.public_demo:
        if not session_is_valid(db, request.cookies.get(COOKIE_NAME)):
            raise HTTPException(status_code=401, detail="sign in to see traffic")
    now = utcnow()
    day = now - timedelta(days=1)
    week = now - timedelta(days=7)
    month = now - timedelta(days=30)

    pages_today = db.scalar(
        select(func.count(PageView.id)).where(PageView.at >= day, PageView.kind == "page")
    ) or 0
    api_today = db.scalar(
        select(func.count(PageView.id)).where(PageView.at >= day, PageView.kind == "api")
    ) or 0
    refused_today = db.scalar(
        select(func.count(PageView.id)).where(PageView.at >= day, PageView.status.in_(SECURITY_STATUSES))
    ) or 0

    top_pages = db.execute(
        select(PageView.path, func.count(PageView.id).label("hits"))
        .where(PageView.at >= week, PageView.kind == "page")
        .group_by(PageView.path)
        .order_by(func.count(PageView.id).desc())
        .limit(10)
    ).all()
    sources = db.execute(
        select(PageView.referrer_host, func.count(PageView.id).label("hits"))
        .where(PageView.at >= week, PageView.referrer_host.isnot(None))
        .group_by(PageView.referrer_host)
        .order_by(func.count(PageView.id).desc())
        .limit(8)
    ).all()
    devices = db.execute(
        select(PageView.device, func.count(PageView.id).label("hits"))
        .where(PageView.at >= week)
        .group_by(PageView.device)
        .order_by(func.count(PageView.id).desc())
    ).all()
    countries = db.execute(
        select(PageView.country, func.count(PageView.id).label("hits"))
        .where(PageView.at >= week, PageView.country.isnot(None))
        .group_by(PageView.country)
        .order_by(func.count(PageView.id).desc())
        .limit(6)
    ).all()
    refused = db.execute(
        select(PageView.path, PageView.status, func.count(PageView.id).label("hits"))
        .where(PageView.at >= week, PageView.status.in_(SECURITY_STATUSES))
        .group_by(PageView.path, PageView.status)
        .order_by(func.count(PageView.id).desc())
        .limit(8)
    ).all()

    keys = db.scalar(select(func.count(ApiKey.id))) or 0
    decisions = db.scalar(select(func.count(DecisionLog.id))) or 0

    def rows(pairs):
        return "".join(
            f"<tr><td>{a if a is not None else 'direct'}</td><td>{b}</td></tr>" for a, b in pairs
        ) or "<tr><td colspan=2>nothing yet</td></tr>"

    def cards(title, table):
        return f"<section><h2>{title}</h2><table>{table}</table></section>"

    html = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>CardWatch traffic</title>
<style>
body{{font-family:system-ui,sans-serif;margin:0;background:#f6f4ef;color:#14110d}}
main{{max-width:900px;margin:0 auto;padding:24px}}
h1{{font-size:22px;margin:0 0 4px}}
p.sub{{color:#6b6560;margin:0 0 24px;font-size:14px}}
.grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:12px;margin-bottom:24px}}
.tile{{background:#fff;border:1px solid #e2ddd3;border-radius:10px;padding:14px}}
.tile b{{display:block;font-size:26px;margin-top:6px}}
.tile span{{font-size:11px;letter-spacing:.12em;text-transform:uppercase;color:#6b6560}}
section{{background:#fff;border:1px solid #e2ddd3;border-radius:10px;padding:14px;margin-bottom:14px}}
h2{{font-size:14px;margin:0 0 10px}}
table{{width:100%;border-collapse:collapse;font-size:13px}}
td{{padding:6px 0;border-bottom:1px solid #f0ece4}}
td:last-child{{text-align:right;color:#6b6560}}
</style></head><body><main>
<h1>CardWatch traffic</h1>
<p class="sub">One row per request. No cookies, no addresses, no card numbers.</p>
<div class="grid">
  <div class="tile"><span>Pages today</span><b>{pages_today}</b></div>
  <div class="tile"><span>API calls today</span><b>{api_today}</b></div>
  <div class="tile"><span>Visitors 7 days</span><b>{_unique(db, week)}</b></div>
  <div class="tile"><span>Visitors 30 days</span><b>{_unique(db, month)}</b></div>
  <div class="tile"><span>Refused today</span><b>{refused_today}</b></div>
  <div class="tile"><span>Sandbox keys issued</span><b>{keys}</b></div>
</div>
{cards("Pages opened in 7 days", rows(top_pages))}
{cards("Where they came from", rows(sources))}
{cards("Device", rows(devices))}
{cards("Country", rows(countries))}
{cards("Refused calls in 7 days", rows(refused))}
{cards("Charges decided", f"<tr><td>all time</td><td>{decisions}</td></tr>")}
</main></body></html>"""
    return HTMLResponse(html)
