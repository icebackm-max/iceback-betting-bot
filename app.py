from __future__ import annotations

import asyncio
import math
import os
import time
from datetime import date, datetime, timedelta, timezone
from typing import Any

import httpx
from dotenv import load_dotenv
from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from itsdangerous import BadSignature, URLSafeSerializer
from sqlalchemy import Date, DateTime, Float, Integer, String, create_engine, select
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker

load_dotenv()

APP_NAME = "ICEBACK FOOTBALL AI"
API_KEY = os.getenv("API_FOOTBALL_KEY", "").strip()
API_BASE = os.getenv("API_FOOTBALL_BASE_URL", "https://v3.football.api-sports.io").rstrip("/")
ADMIN_KEY = os.getenv("ADMIN_API_KEY", "")
VIP_CODE = os.getenv("VIP_ACCESS_CODE", "")
SECRET_KEY = os.getenv("SECRET_KEY", "local-only-change-me")
LOOKBACK = max(7, min(int(os.getenv("DATA_LOOKBACK_DAYS", "30")), 90))
LOOKAHEAD = max(1, min(int(os.getenv("DATA_LOOKAHEAD_DAYS", "7")), 14))
MIN_PROB = max(0.50, min(float(os.getenv("MIN_SIGNAL_PROBABILITY", "0.60")), 0.90))

database_url = os.getenv("DATABASE_URL", "sqlite:///./iceback.db")
if database_url.startswith("postgres://"):
    database_url = database_url.replace("postgres://", "postgresql+psycopg://", 1)
elif database_url.startswith("postgresql://"):
    database_url = database_url.replace("postgresql://", "postgresql+psycopg://", 1)
connect_args = {"check_same_thread": False} if database_url.startswith("sqlite") else {}
engine = create_engine(database_url, pool_pre_ping=True, connect_args=connect_args)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

class Base(DeclarativeBase):
    pass

class Fixture(Base):
    __tablename__ = "fixtures"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    provider_id: Mapped[int] = mapped_column(Integer, unique=True, index=True)
    kickoff: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    league: Mapped[str] = mapped_column(String(160), default="Unknown")
    country: Mapped[str] = mapped_column(String(100), default="")
    home_team: Mapped[str] = mapped_column(String(160))
    away_team: Mapped[str] = mapped_column(String(160))
    home_goals: Mapped[int | None] = mapped_column(Integer, nullable=True)
    away_goals: Mapped[int | None] = mapped_column(Integer, nullable=True)
    status: Mapped[str] = mapped_column(String(30), default="NS")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))

Base.metadata.create_all(engine)
app = FastAPI(title=APP_NAME, version="0.1.0", description="Evidence-led football analytics. No fixed-match claims.")
app.mount("/static", StaticFiles(directory="static"), name="static")
templates = Jinja2Templates(directory="templates")
signer = URLSafeSerializer(SECRET_KEY, salt="iceback-vip")
SCAN_COOLDOWN_SECONDS = 600
_scan_lock = asyncio.Lock()
_last_scan_at = 0.0

def poisson(lam: float, goals: int) -> float:
    return math.exp(-lam) * (lam ** goals) / math.factorial(goals)

def poisson_markets(home_xg: float, away_xg: float) -> dict[str, float]:
    home = [poisson(home_xg, i) for i in range(8)]
    away = [poisson(away_xg, i) for i in range(8)]
    p_home = p_draw = p_away = p_over15 = p_over25 = p_btts = 0.0
    for h, ph in enumerate(home):
        for a, pa in enumerate(away):
            p = ph * pa
            if h > a: p_home += p
            elif h == a: p_draw += p
            else: p_away += p
            if h + a >= 2: p_over15 += p
            if h + a >= 3: p_over25 += p
            if h > 0 and a > 0: p_btts += p
    return {"home_win": p_home, "draw": p_draw, "away_win": p_away,
            "over_1_5": p_over15, "over_2_5": p_over25, "btts_yes": p_btts}

def team_rates(db, team: str, before: datetime) -> tuple[float, float, int]:
    rows = db.scalars(select(Fixture).where(
        ((Fixture.home_team == team) | (Fixture.away_team == team)),
        Fixture.home_goals.is_not(None), Fixture.away_goals.is_not(None),
        Fixture.kickoff < before
    ).order_by(Fixture.kickoff.desc()).limit(12)).all()
    if len(rows) < 3:
        return 1.25, 1.25, len(rows)
    scored = conceded = 0
    for row in rows:
        if row.home_team == team:
            scored += int(row.home_goals or 0); conceded += int(row.away_goals or 0)
        else:
            scored += int(row.away_goals or 0); conceded += int(row.home_goals or 0)
    return max(0.25, scored / len(rows)), max(0.25, conceded / len(rows)), len(rows)

def make_prediction(db, fixture: Fixture) -> dict[str, Any]:
    hs, hc, hn = team_rates(db, fixture.home_team, fixture.kickoff)
    aws, awc, an = team_rates(db, fixture.away_team, fixture.kickoff)
    # Blend each team's recent attack with its opponent's recent concession rate.
    home_xg = max(0.20, min(3.5, (hs + awc) / 2 * 1.08))
    away_xg = max(0.20, min(3.5, (aws + hc) / 2 * 0.94))
    probs = poisson_markets(home_xg, away_xg)
    market, probability = max(probs.items(), key=lambda item: item[1])
    sample = min(hn, an)
    quality = "Low" if sample < 5 else ("Moderate" if sample < 9 else "Stronger")
    return {
        "fixture_id": fixture.provider_id, "kickoff": fixture.kickoff.isoformat(),
        "league": fixture.league, "country": fixture.country,
        "home": fixture.home_team, "away": fixture.away_team,
        "home_xg": round(home_xg, 2), "away_xg": round(away_xg, 2),
        "market": market.replace("_", " ").title(),
        "probability": round(probability * 100, 1),
        "probabilities": {k: round(v * 100, 1) for k, v in probs.items()},
        "sample_matches": sample, "data_quality": quality,
        "signal": probability >= MIN_PROB and sample >= 5,
        "note": "Model estimate from recent stored results; not a guarantee or a fixed-match claim."
    }

def is_vip(request: Request) -> bool:
    token = request.cookies.get("iceback_vip")
    if not token: return False
    try:
        return signer.loads(token) == "vip"
    except BadSignature:
        return False

async def fetch_provider_fixtures(day: date) -> list[dict[str, Any]]:
    if not API_KEY:
        raise RuntimeError("API_FOOTBALL_KEY is not configured.")
    async with httpx.AsyncClient(timeout=25) as client:
        response = await client.get(f"{API_BASE}/fixtures", params={"date": day.isoformat()},
                                    headers={"x-apisports-key": API_KEY})
        response.raise_for_status()
        payload = response.json()
        if payload.get("errors"):
            raise RuntimeError("Football data provider returned an API error.")
        return payload.get("response", [])

@app.get("/health")
def health():
    return {"status": "ok", "service": "iceback-football-ai", "time": datetime.now(timezone.utc).isoformat()}

@app.get("/", response_class=HTMLResponse)
def dashboard(request: Request):
    with SessionLocal() as db:
        now = datetime.now(timezone.utc)
        fixtures = db.scalars(select(Fixture).where(Fixture.kickoff >= now).order_by(Fixture.kickoff).limit(100)).all()
        predictions = [make_prediction(db, f) for f in fixtures]
        vip = is_vip(request)
        visible = predictions if vip else [p for p in predictions if p["signal"]][:12]
        total = db.query(Fixture).count()
        finished = db.query(Fixture).filter(Fixture.home_goals.is_not(None)).count()
        return templates.TemplateResponse("index.html", {
            "request": request, "brand": APP_NAME, "predictions": visible,
            "vip": vip, "total": total, "finished": finished,
            "api_ready": bool(API_KEY), "minimum": int(MIN_PROB * 100),
            "now": now.strftime("%d %b %Y %H:%M UTC")
        })

@app.get("/api/signals")
def signals(request: Request):
    with SessionLocal() as db:
        now = datetime.now(timezone.utc)
        rows = db.scalars(select(Fixture).where(Fixture.kickoff >= now).order_by(Fixture.kickoff).limit(100)).all()
        predictions = [make_prediction(db, f) for f in rows]
        if not is_vip(request):
            predictions = [p for p in predictions if p["signal"]][:12]
        return {"count": len(predictions), "signals": predictions}

@app.post("/vip/activate")
async def activate_vip(request: Request):
    form = await request.form()
    code = str(form.get("code", ""))
    if not VIP_CODE or code != VIP_CODE:
        raise HTTPException(status_code=403, detail="Invalid VIP access code.")
    response = RedirectResponse("/", status_code=303)
    response.set_cookie("iceback_vip", signer.dumps("vip"), httponly=True, secure=os.getenv("APP_ENV") == "production",
                        samesite="lax", max_age=60 * 60 * 24 * 30)
    return response

@app.post("/vip/logout")
def logout():
    response = RedirectResponse("/", status_code=303)
    response.delete_cookie("iceback_vip")
    return response

@app.post("/api/sync")
async def sync_fixtures(x_admin_key: str | None = Header(default=None)):
    if not ADMIN_KEY or x_admin_key != ADMIN_KEY:
        raise HTTPException(status_code=401, detail="Unauthorized.")
    if not API_KEY:
        raise HTTPException(status_code=503, detail="Set API_FOOTBALL_KEY in Render environment variables.")
    today = date.today()
    # Collect history once; subsequent scans refresh only upcoming dates to conserve API quota.
    with SessionLocal() as check_db:
        has_history = check_db.query(Fixture).count() > 0
    if has_history:
        days = [today + timedelta(days=i) for i in range(0, LOOKAHEAD + 1)]
    else:
        days = [today - timedelta(days=i) for i in range(LOOKBACK, -LOOKAHEAD - 1, -1)]
    inserted = updated = 0
    try:
        provider_rows = []
        for day in days:
            provider_rows.extend(await fetch_provider_fixtures(day))
        with SessionLocal() as db:
            for item in provider_rows:
                fx = item.get("fixture", {}); teams = item.get("teams", {})
                goals = item.get("goals", {}); league = item.get("league", {})
                kickoff_raw = fx.get("date")
                if not fx.get("id") or not kickoff_raw: continue
                kickoff = datetime.fromisoformat(kickoff_raw.replace("Z", "+00:00"))
                row = db.scalar(select(Fixture).where(Fixture.provider_id == int(fx["id"])))
                if row is None:
                    row = Fixture(provider_id=int(fx["id"]), kickoff=kickoff,
                                  home_team=teams.get("home", {}).get("name", "Unknown"),
                                  away_team=teams.get("away", {}).get("name", "Unknown"))
                    db.add(row); inserted += 1
                else: updated += 1
                row.kickoff = kickoff
                row.league = league.get("name", "Unknown")
                row.country = league.get("country", "")
                row.home_team = teams.get("home", {}).get("name", "Unknown")
                row.away_team = teams.get("away", {}).get("name", "Unknown")
                row.status = fx.get("status", {}).get("short", "NS")
                row.home_goals = goals.get("home") if row.status in {"FT", "AET", "PEN"} else None
                row.away_goals = goals.get("away") if row.status in {"FT", "AET", "PEN"} else None
                row.updated_at = datetime.now(timezone.utc)
            db.commit()
    except (httpx.HTTPError, RuntimeError, ValueError) as exc:
        raise HTTPException(status_code=502, detail=f"Football data sync failed: {str(exc)[:180]}")
    return {"status": "ok", "inserted": inserted, "updated": updated, "provider_records": len(provider_rows)}

@app.post("/api/scan")
async def scan_now():
    """Refresh fixtures and return upcoming fixtures ranked by model estimate."""
    global _last_scan_at
    if not API_KEY:
        raise HTTPException(status_code=503, detail="Add API_FOOTBALL_KEY in Render before scanning.")
    if not ADMIN_KEY:
        raise HTTPException(status_code=503, detail="Add ADMIN_API_KEY in Render before scanning.")
    async with _scan_lock:
        now_mono = time.monotonic()
        remaining = SCAN_COOLDOWN_SECONDS - (now_mono - _last_scan_at)
        if remaining > 0:
            raise HTTPException(status_code=429, detail=f"Scanner cooling down. Try again in about {int(remaining / 60) + 1} minute(s).")
        sync_result = await sync_fixtures(x_admin_key=ADMIN_KEY)
        _last_scan_at = time.monotonic()
    with SessionLocal() as db:
        now = datetime.now(timezone.utc)
        fixtures = db.scalars(select(Fixture).where(Fixture.kickoff >= now).order_by(Fixture.kickoff).limit(500)).all()
        ranked = [make_prediction(db, fixture) for fixture in fixtures]
        ranked.sort(key=lambda item: (item["probability"], item["sample_matches"]), reverse=True)
        for index, item in enumerate(ranked, start=1):
            item["rank"] = index
            if item["sample_matches"] < 5:
                item["risk_level"] = "High uncertainty"
            elif item["probability"] >= 70 and item["sample_matches"] >= 8:
                item["risk_level"] = "Lower model uncertainty"
            else:
                item["risk_level"] = "Moderate uncertainty"
        return {
            "status": "ok",
            "scanned_at": datetime.now(timezone.utc).isoformat(),
            "fixtures_scanned": len(ranked),
            "qualified_signals": sum(1 for item in ranked if item["signal"]),
            "sync": sync_result,
            "signals": ranked,
            "notice": "Model estimates only. Risk labels describe data uncertainty, not betting safety."
        }

@app.get("/api/stats")
def stats():
    with SessionLocal() as db:
        return {"fixtures_stored": db.query(Fixture).count(),
                "completed_fixtures": db.query(Fixture).filter(Fixture.home_goals.is_not(None)).count(),
                "data_provider_configured": bool(API_KEY), "minimum_signal_probability": MIN_PROB}
