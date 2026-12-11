from datetime import date
from pydantic import BaseModel, Field


class WatchlistIn(BaseModel):
    symbol: str = Field(min_length=1, max_length=20)


class WatchlistOut(BaseModel):
    id: int
    symbol: str


class DailyPriceOut(BaseModel):
    id: int
    symbol: str
    date: date
    open: float
    high: float
    low: float
    close: float
    volume: int


class MarketSummaryOut(BaseModel):
    symbol: str
    latest_date: date | None
    latest_close: float | None
    average_close: float | None
    days_count: int