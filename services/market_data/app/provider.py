import os
import httpx


class TwelveDataProvider:
    BASE_URL = "https://api.twelvedata.com/time_series"

    def __init__(self, api_key: str | None = None, timeout_s: float = 10.0) -> None:
        self.api_key = api_key if api_key is not None else os.getenv("TWELVEDATA_API_KEY", "")
        self.timeout_s = timeout_s

    async def fetch_daily_ohlcv(self, symbol: str, outputsize: int = 30) -> dict:
        if not self.api_key or self.api_key == "inserisci_qui_la_tua_api_key":
            raise ValueError("TWELVEDATA_API_KEY non configurata")

        params = {
            "symbol": symbol.upper(),
            "interval": "1day",
            "outputsize": outputsize,
            "apikey": self.api_key,
        }
        async with httpx.AsyncClient(timeout=self.timeout_s) as client:
            response = await client.get(self.BASE_URL, params=params)
            response.raise_for_status()
            data = response.json()

        if isinstance(data, dict) and data.get("status") == "error":
            raise RuntimeError(f"Errore Twelve Data per {symbol}: {data.get('message')}")

        return data