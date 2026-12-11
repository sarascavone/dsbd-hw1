from datetime import date, datetime, timezone
import json
import os
import urllib.parse
import urllib.request
from zoneinfo import ZoneInfo

from fastapi import Depends, FastAPI, HTTPException, Query, Response
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db import Base, engine, get_session
from app.models import DailyPrice, WatchlistItem
from app.schemas import DailyPriceOut, MarketSummaryOut, WatchlistIn, WatchlistOut

Base.metadata.create_all(engine)

TWELVEDATA_API_KEY = os.getenv("TWELVEDATA_API_KEY", "")
TWELVEDATA_BASE_URL = "https://api.twelvedata.com/time_series"
NYSE_TZ = ZoneInfo("America/New_York")

app = FastAPI(title="market-data")


def _normalize_symbol(symbol: str) -> str:
    return symbol.strip().upper()


def _fetch_time_series(symbol: str, outputsize: int) -> list[dict]:
    if not TWELVEDATA_API_KEY:
        raise HTTPException(status_code=500, detail="TWELVEDATA_API_KEY not configured")

    params = urllib.parse.urlencode(
        {
            "symbol": symbol,
            "interval": "1day",
            "outputsize": outputsize,
            "apikey": TWELVEDATA_API_KEY,
        }
    )
    url = f"{TWELVEDATA_BASE_URL}?{params}"
    try:
        with urllib.request.urlopen(url, timeout=10.0) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"error calling Twelve Data: {exc}")

    if payload.get("status") == "error" or "values" not in payload:
        raise HTTPException(
            status_code=502,
            detail=payload.get("message", "invalid response from Twelve Data"),
        )
    return payload["values"]


def _upsert_bars(session: Session, symbol: str, bars: list[dict]) -> int:
    saved = 0
    for item in bars:
        bar_date = date.fromisoformat(item["datetime"][:10])
        existing = session.scalars(
            select(DailyPrice).where(
                DailyPrice.symbol == symbol,
                DailyPrice.date == bar_date,
            )
        ).first()

        open_val = float(item["open"])
        high_val = float(item["high"])
        low_val = float(item["low"])
        close_val = float(item["close"])
        volume_val = int(float(item.get("volume", 0)))

        if existing is None:
            row = DailyPrice(
                symbol=symbol,
                date=bar_date,
                open=open_val,
                high=high_val,
                low=low_val,
                close=close_val,
                volume=volume_val,
            )
            session.add(row)
            saved += 1
        else:
            existing.open = open_val
            existing.high = high_val
            existing.low = low_val
            existing.close = close_val
            existing.volume = volume_val
            saved += 1

    session.commit()
    return saved


def _nyse_has_closed_today() -> bool:
    now_ny = datetime.now(timezone.utc).astimezone(NYSE_TZ)
    # NYSE chiude alle 16:00 ora di New York (lun-ven)
    return now_ny.weekday() < 5 and (now_ny.hour > 16 or (now_ny.hour == 16 and now_ny.minute >= 0))


@app.get("/health")
def health():
    return {
        "status": "ok",
        "service": "market-data",
        "db_configured": bool(os.getenv("DATABASE_URL")),
        "api_key_configured": bool(TWELVEDATA_API_KEY),
    }


@app.post("/watchlist", response_model=WatchlistOut, status_code=201)
def add_to_watchlist(data: WatchlistIn, session: Session = Depends(get_session)):
    sym = _normalize_symbol(data.symbol)
    item = WatchlistItem(symbol=sym)
    session.add(item)
    try:
        session.commit()
    except IntegrityError:
        session.rollback()
        raise HTTPException(status_code=409, detail="symbol already in watchlist")
    session.refresh(item)
    return item


@app.get("/watchlist", response_model=list[WatchlistOut])
def list_watchlist(session: Session = Depends(get_session)):
    return session.scalars(select(WatchlistItem).order_by(WatchlistItem.id)).all()


@app.delete("/watchlist/{symbol}", status_code=204)
def remove_from_watchlist(symbol: str, session: Session = Depends(get_session)):
    sym = _normalize_symbol(symbol)
    item = session.scalars(select(WatchlistItem).where(WatchlistItem.symbol == sym)).first()
    if item is None:
        raise HTTPException(status_code=404, detail="symbol not found in watchlist")
    session.delete(item)
    session.commit()
    return Response(status_code=204)


@app.post("/market-data/{symbol}/sync", response_model=list[DailyPriceOut])
def sync_history(
    symbol: str,
    days: int = Query(default=30, ge=1, le=365),
    session: Session = Depends(get_session),
):
    sym = _normalize_symbol(symbol)
    bars = _fetch_time_series(sym, outputsize=days)
    _upsert_bars(session, sym, bars)
    rows = session.scalars(
        select(DailyPrice)
        .where(DailyPrice.symbol == sym)
        .order_by(DailyPrice.date.desc())
        .limit(days)
    ).all()
    return rows


@app.post("/market-data/daily-close")
def collect_daily_close(
    symbol: str | None = Query(default=None),
    session: Session = Depends(get_session),
):
    if symbol:
        symbols = [_normalize_symbol(symbol)]
    else:
        rows = session.scalars(select(WatchlistItem).order_by(WatchlistItem.id)).all()
        symbols = [r.symbol for r in rows]

    results = []
    for sym in symbols:
        bars = _fetch_time_series(sym, outputsize=2)
        _upsert_bars(session, sym, bars[:1])
        latest = session.scalars(
            select(DailyPrice)
            .where(DailyPrice.symbol == sym)
            .order_by(DailyPrice.date.desc())
        ).first()
        results.append(
            {
                "symbol": sym,
                "latest_date": latest.date.isoformat() if latest else None,
                "latest_close": latest.close if latest else None,
            }
        )

    return {
        "nyse_closed_today": _nyse_has_closed_today(),
        "updated": results,
    }


@app.get("/market-data/{symbol}/summary", response_model=MarketSummaryOut)
def get_summary(
    symbol: str,
    days: int = Query(default=5, ge=1, le=365),
    session: Session = Depends(get_session),
):
    sym = _normalize_symbol(symbol)
    rows = session.scalars(
        select(DailyPrice)
        .where(DailyPrice.symbol == sym)
        .order_by(DailyPrice.date.desc())
        .limit(days)
    ).all()

    if not rows:
        raise HTTPException(status_code=404, detail="no market data found for symbol")

    latest = rows[0]
    avg_close = sum(r.close for r in rows) / len(rows)

    return MarketSummaryOut(
        symbol=sym,
        latest_date=latest.date,
        latest_close=latest.close,
        average_close=round(avg_close, 4),
        days_count=len(rows),
    )