from contextlib import asynccontextmanager
import os
import threading
import urllib.error
import urllib.request

from fastapi import Depends, FastAPI, HTTPException, Response
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db import Base, get_session
from app.models import Portfolio, Position
from app.schemas import ApplyOrderIn, PortfolioOpenIn, PortfolioOut, PositionOut

Base.metadata.create_all(bind=get_session_engine() if False else __import__("app.db", fromlist=["engine"]).engine)

INITIAL_CASH = 10000.0
USERS_URL = os.getenv("USERS_URL", "http://users:8000")
GRPC_PORT = int(os.getenv("PORTFOLIO_GRPC_PORT", "50051"))


class PortfolioNotFoundError(Exception):
    pass


class InsufficientFundsError(Exception):
    pass


class InsufficientSharesError(Exception):
    pass


def _normalize_symbol(symbol: str) -> str:
    return symbol.strip().upper()


def _verify_user_exists(user_id: int) -> None:
    if not USERS_URL:
        return
    url = f"{USERS_URL.rstrip('/')}/users/{user_id}"
    try:
        with urllib.request.urlopen(url, timeout=3.0) as resp:
            if resp.status == 200:
                return
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            raise HTTPException(status_code=404, detail="user not found")
        raise HTTPException(status_code=502, detail="error verifying user")
    except urllib.error.URLError:
        raise HTTPException(status_code=502, detail="users service unreachable")


def _build_portfolio_out(session: Session, pf: Portfolio) -> PortfolioOut:
    pos_rows = session.scalars(
        select(Position)
        .where(Position.user_id == pf.user_id, Position.quantity > 0)
        .order_by(Position.symbol)
    ).all()
    return PortfolioOut(
        id=pf.id,
        user_id=pf.user_id,
        cash_balance=round(pf.cash_balance, 4),
        positions=[PositionOut(symbol=p.symbol, quantity=p.quantity) for p in pos_rows],
    )


def apply_order_to_db(
    session: Session,
    *,
    user_id: int,
    symbol: str,
    side: str,
    quantity: int,
    price: float,
) -> PortfolioOut:
    pf = session.scalars(select(Portfolio).where(Portfolio.user_id == user_id)).first()
    if pf is None:
        raise PortfolioNotFoundError("portfolio not found")

    sym = _normalize_symbol(symbol)
    norm_side = side.strip().upper()
    total_amount = round(quantity * price, 4)

    pos = session.scalars(
        select(Position).where(Position.user_id == user_id, Position.symbol == sym)
    ).first()

    if norm_side == "BUY":
        if pf.cash_balance < total_amount:
            raise InsufficientFundsError("insufficient cash")
        pf.cash_balance = round(pf.cash_balance - total_amount, 4)
        if pos is None:
            pos = Position(user_id=user_id, symbol=sym, quantity=quantity)
            session.add(pos)
        else:
            pos.quantity += quantity
    elif norm_side == "SELL":
        if pos is None or pos.quantity < quantity:
            raise InsufficientSharesError("insufficient shares")
        pos.quantity -= quantity
        pf.cash_balance = round(pf.cash_balance + total_amount, 4)
    else:
        raise ValueError("invalid order side")

    session.commit()
    session.refresh(pf)
    return _build_portfolio_out(session, pf)


@asynccontextmanager
async def lifespan(app: FastAPI):
    from app.grpc_server import serve_grpc

    stop_event = threading.Event()
    grpc_thread = threading.Thread(
        target=serve_grpc,
        args=(GRPC_PORT, stop_event),
        daemon=True,
    )
    grpc_thread.start()
    try:
        yield
    finally:
        stop_event.set()
        grpc_thread.join(timeout=3.0)


app = FastAPI(title="portfolio", lifespan=lifespan)


@app.get("/health")
def health():
    return {
        "status": "ok",
        "service": "portfolio",
        "db_configured": bool(os.getenv("DATABASE_URL")),
        "initial_cash": INITIAL_CASH,
    }


@app.post("/portfolios", response_model=PortfolioOut, status_code=201)
def open_portfolio(data: PortfolioOpenIn, session: Session = Depends(get_session)):
    _verify_user_exists(data.user_id)

    pf = Portfolio(user_id=data.user_id, cash_balance=INITIAL_CASH)
    session.add(pf)
    try:
        session.commit()
    except IntegrityError:
        session.rollback()
        raise HTTPException(status_code=409, detail="portfolio already exists for user")
    session.refresh(pf)
    return _build_portfolio_out(session, pf)


@app.get("/portfolios/{user_id}", response_model=PortfolioOut)
def get_portfolio(user_id: int, session: Session = Depends(get_session)):
    pf = session.scalars(select(Portfolio).where(Portfolio.user_id == user_id)).first()
    if pf is None:
        raise HTTPException(status_code=404, detail="portfolio not found")
    return _build_portfolio_out(session, pf)


@app.post("/portfolios/apply-order", response_model=PortfolioOut)
def apply_order(data: ApplyOrderIn, session: Session = Depends(get_session)):
    try:
        return apply_order_to_db(
            session,
            user_id=data.user_id,
            symbol=data.symbol,
            side=data.side,
            quantity=data.quantity,
            price=data.price,
        )
    except PortfolioNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except (InsufficientFundsError, InsufficientSharesError) as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.delete("/users/{user_id}", status_code=204)
def delete_user_portfolio(user_id: int, session: Session = Depends(get_session)):
    session.execute(delete(Position).where(Position.user_id == user_id))
    session.execute(delete(Portfolio).where(Portfolio.user_id == user_id))
    session.commit()
    return Response(status_code=204)