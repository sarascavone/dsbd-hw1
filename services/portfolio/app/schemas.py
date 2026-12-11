from typing import Literal
from pydantic import BaseModel, Field


class PortfolioOpenIn(BaseModel):
    user_id: int = Field(gt=0)


class PositionOut(BaseModel):
    symbol: str
    quantity: int


class PortfolioOut(BaseModel):
    id: int
    user_id: int
    cash_balance: float
    positions: list[PositionOut] = []


class ApplyOrderIn(BaseModel):
    user_id: int = Field(gt=0)
    symbol: str = Field(min_length=1, max_length=20)
    side: Literal["BUY", "SELL"]
    quantity: int = Field(gt=0)
    price: float = Field(gt=0)