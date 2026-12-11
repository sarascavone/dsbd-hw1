from datetime import datetime
from typing import Literal
from pydantic import BaseModel, Field


class OrderCreateIn(BaseModel):
    user_id: int = Field(gt=0)
    symbol: str = Field(min_length=1, max_length=20)
    side: Literal["BUY", "SELL"]
    quantity: int = Field(gt=0)


class OrderOut(BaseModel):
    id: int
    user_id: int
    symbol: str
    side: str
    quantity: int
    price: float
    total_amount: float
    status: str
    reason: str | None = None
    created_at: datetime