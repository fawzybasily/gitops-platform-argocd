"""service-desk-lite: tickets, service status and an outage banner."""
import json
import secrets
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, Header, HTTPException, status
from fastapi.responses import HTMLResponse
from prometheus_client import Counter, Gauge, make_asgi_app
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app import models
from app.config import get_settings
from app.db import Base, SessionLocal, engine, get_db
from app.schemas import BannerIO, ServiceOut, ServiceUpdate, TicketIn, TicketOut, TicketUpdate

TICKETS_CREATED = Counter("servicedesk_tickets_created_total", "Tickets created", ["priority"])
SERVICES_DOWN = Gauge("servicedesk_services_in_outage", "Services currently in outage")


def _seed(db: Session) -> None:
    """Load sample services on first start (idempotent)."""
    if db.scalar(select(models.Service).limit(1)) is None:
        path = Path(get_settings().seed_file)
        if path.exists():
            for item in json.loads(path.read_text(encoding="utf-8")):
                db.add(models.Service(name=item["name"], status=item.get("status", "operational")))
    if db.get(models.Banner, 1) is None:
        db.add(models.Banner(id=1))
    db.commit()


def _refresh_gauge(db: Session) -> None:
    down = db.scalars(select(models.Service).where(models.Service.status == "outage")).all()
    SERVICES_DOWN.set(len(down))


@asynccontextmanager
async def lifespan(_: FastAPI):
    # Demo only: a real service would run Alembic migrations as a pre-sync Job.
    Base.metadata.create_all(engine)
    with SessionLocal() as db:
        _seed(db)
        _refresh_gauge(db)
    yield


app = FastAPI(title="service-desk-lite", version="0.1.0", lifespan=lifespan)
app.mount("/metrics", make_asgi_app())


def require_admin(x_admin_token: str = Header(default="")) -> None:
    expected = get_settings().admin_token
    if not x_admin_token or not secrets.compare_digest(x_admin_token, expected):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "admin token required")


# --- health -----------------------------------------------------------------
@app.get("/healthz")
def healthz() -> dict:
    return {"status": "ok", "env": get_settings().app_env}


@app.get("/readyz")
def readyz(db: Session = Depends(get_db)) -> dict:
    try:
        db.execute(text("SELECT 1"))
    except Exception as exc:  # pragma: no cover - exercised only without a DB
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "database unavailable") from exc
    return {"status": "ready"}


# --- tickets ----------------------------------------------------------------
@app.get("/api/tickets", response_model=list[TicketOut])
def list_tickets(status_filter: str | None = None, db: Session = Depends(get_db)):
    query = select(models.Ticket).order_by(models.Ticket.id.desc())
    if status_filter:
        query = query.where(models.Ticket.status == status_filter)
    return db.scalars(query).all()


@app.post("/api/tickets", response_model=TicketOut, status_code=status.HTTP_201_CREATED)
def create_ticket(payload: TicketIn, db: Session = Depends(get_db)):
    ticket = models.Ticket(**payload.model_dump())
    db.add(ticket)
    db.commit()
    db.refresh(ticket)
    TICKETS_CREATED.labels(priority=ticket.priority).inc()
    return ticket


@app.patch("/api/tickets/{ticket_id}", response_model=TicketOut)
def update_ticket(ticket_id: int, payload: TicketUpdate, db: Session = Depends(get_db)):
    ticket = db.get(models.Ticket, ticket_id)
    if ticket is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "ticket not found")
    ticket.status = payload.status
    db.commit()
    db.refresh(ticket)
    return ticket


# --- service status ---------------------------------------------------------
@app.get("/api/services", response_model=list[ServiceOut])
def list_services(db: Session = Depends(get_db)):
    return db.scalars(select(models.Service).order_by(models.Service.name)).all()


@app.put("/api/services/{name}", response_model=ServiceOut, dependencies=[Depends(require_admin)])
def set_service_status(name: str, payload: ServiceUpdate, db: Session = Depends(get_db)):
    service = db.get(models.Service, name)
    if service is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "service not found")
    service.status = payload.status
    db.commit()
    db.refresh(service)
    _refresh_gauge(db)
    return service


# --- outage banner ----------------------------------------------------------
@app.get("/api/banner", response_model=BannerIO)
def get_banner(db: Session = Depends(get_db)):
    forced = get_settings().default_banner
    if forced:
        return BannerIO(message=forced, active=True)
    return db.get(models.Banner, 1) or BannerIO()


@app.put("/api/banner", response_model=BannerIO, dependencies=[Depends(require_admin)])
def set_banner(payload: BannerIO, db: Session = Depends(get_db)):
    banner = db.get(models.Banner, 1) or models.Banner(id=1)
    banner.message, banner.active = payload.message, payload.active
    db.add(banner)
    db.commit()
    return banner


@app.get("/", response_class=HTMLResponse)
def index() -> str:
    # Tiny read-only status page; data is rendered client-side via textContent (no HTML injection).
    return """<!doctype html><meta charset="utf-8"><title>Acme Service Desk</title>
<style>body{font-family:sans-serif;max-width:40rem;margin:2rem auto}#b{background:#c62828;color:#fff;padding:.5rem;display:none}</style>
<div id="b"></div><h1>Acme Plastics &ndash; Service Desk</h1><h2>Service status</h2><ul id="s"></ul>
<script>
fetch('/api/banner').then(r=>r.json()).then(b=>{if(b.active){const e=document.getElementById('b');e.textContent=b.message;e.style.display='block'}});
fetch('/api/services').then(r=>r.json()).then(l=>l.forEach(s=>{const li=document.createElement('li');li.textContent=s.name+': '+s.status;document.getElementById('s').append(li)}));
</script>"""
