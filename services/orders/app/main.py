import os
from fastapi import Depends, FastAPI, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session
import httpx

from app.db import Base, engine, get_session
from app.grpc_client import (
    PORTFOLIO_GRPC_TARGET,
    PortfolioGrpcRejectedError,
    PortfolioGrpcTransportError,
    apply_order_via_grpc,
)
from app.models import Order
from app.schemas import OrderCreateIn, OrderOut

Base.metadata.create_all(engine)

MARKET_DATA_URL = os.getenv("MARKET_DATA_URL", "http://market-data:8000")
PORTFOLIO_URL = os.getenv("PORTFOLIO_URL", "http://portfolio:8000")

app = FastAPI(title="orders")


def _normalize_symbol(symbol: str) -> str:
    return symbol.strip().upper()


def _fetch_latest_price(symbol: str) -> float:
    base = MARKET_DATA_URL.rstrip("/")
    candidate_urls = [
        f"{base}/market-data/{symbol}/latest",
        f"{base}/market-data/{symbol}/summary",
        f"{base}/prices/{symbol}/latest",
        f"{base}/symbols/{symbol}/price",
    ]

    last_error_detail = "unable to fetch market price"
    with httpx.Client(timeout=4.0) as client:
        for url in candidate_urls:
            try:
                resp = client.get(url)
            except httpx.RequestError:
                continue

            if resp.status_code == 404:
                last_error_detail = f"market data not found for {symbol}"
                continue

            if resp.status_code == 200:
                payload = resp.json()
                if isinstance(payload, dict):
                    for key in ("latest_close", "latest_price", "price", "close", "last_price"):
                        val = payload.get(key)
                        if isinstance(val, (int, float)) and val > 0:
                            return float(val)

    raise HTTPException(status_code=502, detail=last_error_detail)


def _apply_on_portfolio(
    user_id: int, symbol: str, side: str, quantity: int, price: float
) -> tuple[bool, str | None]:
    try:
        apply_order_via_grpc(
            user_id=user_id,
            symbol=symbol,
            side=side,
            quantity=quantity,
            price=price,
        )
        return True, None
    except PortfolioGrpcRejectedError as exc:
        return False, exc.reason
    except PortfolioGrpcTransportError as exc:
        raise HTTPException(status_code=502, detail=str(exc))


@app.get("/health")
def health():
    return {
        "status": "ok",
        "service": "orders",
        "db_configured": bool(os.getenv("DATABASE_URL")),
        "market_data_url": MARKET_DATA_URL,
        "portfolio_url": PORTFOLIO_URL,
        "portfolio_grpc_target": PORTFOLIO_GRPC_TARGET,
    }


@app.get("/orders", response_model=list[OrderOut])
def list_orders(
    user_id: int | None = Query(default=None, gt=0),
    session: Session = Depends(get_session),
):
    stmt = select(Order).order_by(Order.id.desc())
    if user_id is not None:
        stmt = stmt.where(Order.user_id == user_id)
    return session.scalars(stmt).all()


@app.post("/orders", response_model=OrderOut, status_code=201)
def create_order(data: OrderCreateIn, session: Session = Depends(get_session)):
    sym = _normalize_symbol(data.symbol)
    price = round(_fetch_latest_price(sym), 4)
    total_amount = round(data.quantity * price, 4)

    ok, reject_reason = _apply_on_portfolio(
        user_id=data.user_id,
        symbol=sym,
        side=data.side,
        quantity=data.quantity,
        price=price,
    )

    order = Order(
        user_id=data.user_id,
        symbol=sym,
        side=data.side,
        quantity=data.quantity,
        price=price,
        total_amount=total_amount,
        status="FILLED" if ok else "REJECTED",
        reason=reject_reason,
    )
    session.add(order)
    session.commit()
    session.refresh(order)

    if not ok:
        raise HTTPException(status_code=409, detail=reject_reason or "order rejected")

    return order