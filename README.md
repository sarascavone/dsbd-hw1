# DSBD HW1

Applicazione a microservizi in Python/FastAPI con PostgreSQL e Docker Compose per simulare compravendita di titoli azionari con prezzi giornalieri da Twelve Data e comunicazione gRPC tra `orders` e `portfolio`.

## Servizi e porte

| Servizio      | Porta             | Protocollo / Interfaccia  | Ruolo                                                      |
| `users`       | `8001`            | HTTP / `/docs`            | Registrazione, verifica esistenza e cancellazione utenti   |
| `market-data` | `8002`            | HTTP / `/docs`            | Watchlist, storico/chiusure OHLCV e riepilogo prezzi       |
| `portfolio`   | `8003` / `50051`  | HTTP (`/docs`) e gRPC     | Saldo cash (`10.000 USD`), posizioni e applicazione ordini |
| `orders`      | `8004`            | HTTP / `/docs`            | Creazione ordini (`BUY`/`SELL`) e storico esiti            |
| `grpcui`      | `8085`            | Web UI gRPC               | Test interattivo verso `portfolio:50051`                   |

## Avvio

1. Avvia i container (utilizzando il file `.env` già configurato con la chiave API di Twelve Data):
   ```bash
   docker compose up --build -d
   ```
2. Verifica che i servizi rispondano su `/docs` (e `grpcui` su `http://localhost:8085`).

## Prova rapida con `curl`

```bash
# 1. Crea utente
curl -X POST http://localhost:8001/users \
  -H "Content-Type: application/json" \
  -d '{"email": "alice@example.com"}'

# 2. Apri portafoglio (usa l'id utente restituito)
curl -X POST http://localhost:8003/portfolios \
  -H "Content-Type: application/json" \
  -d '{"user_id": 1}'

# 3. Sincronizza storico e controlla riepilogo simbolo
curl -X POST "http://localhost:8002/market-data/AAPL/sync?days=30"
curl http://localhost:8002/market-data/AAPL/summary

# 4. Invia ordine
curl -X POST http://localhost:8004/orders \
  -H "Content-Type: application/json" \
  -d '{"user_id": 1, "symbol": "AAPL", "side": "BUY", "quantity": 1}'
```