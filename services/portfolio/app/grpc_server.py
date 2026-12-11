import logging
import threading
from concurrent import futures

import grpc
from grpc_reflection.v1alpha import reflection

from app import portfolio_pb2, portfolio_pb2_grpc
from app.db import SessionLocal
from app.main import (
    InsufficientFundsError,
    InsufficientSharesError,
    PortfolioNotFoundError,
    apply_order_to_db,
)

logger = logging.getLogger(__name__)


class PortfolioGrpcServicer(portfolio_pb2_grpc.PortfolioServiceServicer):
    def ApplyOrder(self, request, context):
        session = SessionLocal()
        try:
            pf_out = apply_order_to_db(
                session,
                user_id=request.user_id,
                symbol=request.symbol,
                side=request.side,
                quantity=request.quantity,
                price=request.price,
            )
            return portfolio_pb2.ApplyOrderReply(
                accepted=True,
                reason="",
                cash_balance=float(pf_out.cash_balance),
            )
        except PortfolioNotFoundError as exc:
            session.rollback()
            return portfolio_pb2.ApplyOrderReply(
                accepted=False,
                reason=str(exc),
                cash_balance=0.0,
            )
        except (InsufficientFundsError, InsufficientSharesError) as exc:
            session.rollback()
            return portfolio_pb2.ApplyOrderReply(
                accepted=False,
                reason=str(exc),
                cash_balance=0.0,
            )
        except ValueError as exc:
            session.rollback()
            context.abort(grpc.StatusCode.INVALID_ARGUMENT, str(exc))
        except Exception as exc:
            session.rollback()
            logger.exception("Errore interno in ApplyOrder gRPC")
            context.abort(grpc.StatusCode.INTERNAL, f"database error: {exc}")
        finally:
            session.close()


def serve_grpc(port: int, stop_event: threading.Event) -> None:
    server = grpc.server(futures.ThreadPoolExecutor(max_workers=10))
    portfolio_pb2_grpc.add_PortfolioServiceServicer_to_server(
        PortfolioGrpcServicer(), server
    )

    service_names = (
        portfolio_pb2.DESCRIPTOR.services_by_name["PortfolioService"].full_name,
        reflection.SERVICE_NAME,
    )
    reflection.enable_server_reflection(service_names, server)

    server.add_insecure_port(f"[::]:{port}")
    server.start()
    print(f"Server gRPC portfolio in ascolto sulla porta {port}", flush=True)
    logger.info("Server gRPC portfolio avviato sulla porta %s", port)
    stop_event.wait()
    server.stop(grace=2.0).wait()