import logging
import os
import time
import urllib.error
import urllib.request
import uuid
from fastapi import Depends, FastAPI, HTTPException, Request, Response
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db import Base, engine, get_session
from app.models import User
from app.schemas import UserIn, UserOut

Base.metadata.create_all(engine)

PORTFOLIO_URL = os.getenv("PORTFOLIO_URL")

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s [users] [req_id=%(request_id)s] %(message)s",
)
logger = logging.getLogger("users")


class RequestIdFilter(logging.Filter):
    def filter(self, record):
        if not hasattr(record, "request_id"):
            record.request_id = "-"
        return True


logger.addFilter(RequestIdFilter())
for handler in logging.getLogger().handlers:
    handler.addFilter(RequestIdFilter())

app = FastAPI(title="users")


@app.middleware("http")
async def add_request_id(request: Request, call_next):
    req_id = request.headers.get("X-Request-ID") or str(uuid.uuid4())
    request.state.request_id = req_id
    start = time.perf_counter()

    response = await call_next(request)
    elapsed_ms = (time.perf_counter() - start) * 1000
    response.headers["X-Request-ID"] = req_id

    record = logging.LogRecord(
        name="users",
        level=logging.INFO,
        pathname=__file__,
        lineno=0,
        msg=f"{request.method} {request.url.path} -> {response.status_code} ({elapsed_ms:.1f} ms)",
        args=(),
        exc_info=None,
    )
    record.request_id = req_id
    logger.handle(record)
    return response


@app.get("/health")
def health():
    return {
        "status": "ok",
        "service": "users",
        "db_configured": bool(os.getenv("DATABASE_URL")),
    }


@app.post("/users", response_model=UserOut, status_code=201)
def create_user(data: UserIn, session: Session = Depends(get_session)):
    user = User(**data.model_dump())
    session.add(user)
    try:
        session.commit()
    except IntegrityError:
        session.rollback()
        raise HTTPException(status_code=409, detail="email already exists")
    session.refresh(user)
    return user


@app.get("/users", response_model=list[UserOut])
def list_users(session: Session = Depends(get_session)):
    return session.scalars(select(User).order_by(User.id)).all()


@app.get("/users/{user_id}", response_model=UserOut)
def get_user(user_id: int, session: Session = Depends(get_session)):
    user = session.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="user not found")
    return user


def _delete_user_portfolio(user_id: int, req_id: str) -> None:
    if not PORTFOLIO_URL:
        return
    url = f"{PORTFOLIO_URL.rstrip('/')}/users/{user_id}"
    req = urllib.request.Request(
        url,
        method="DELETE",
        headers={"X-Request-ID": req_id},
    )
    try:
        with urllib.request.urlopen(req, timeout=3.0):
            pass
    except urllib.error.URLError:
        logger.warning(f"Could not delete portfolio data for user {user_id}")


@app.delete("/users/{user_id}", status_code=204)
def delete_user(user_id: int, request: Request, session: Session = Depends(get_session)):
    user = session.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="user not found")
    session.delete(user)
    session.commit()
    _delete_user_portfolio(user_id, getattr(request.state, "request_id", "-"))
    return Response(status_code=204)