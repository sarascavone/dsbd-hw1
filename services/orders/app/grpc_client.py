import os
import grpc

from app import portfolio_pb2, portfolio_pb2_grpc

PORTFOLIO_GRPC_TARGET = os.getenv("PORTFOLIO_GRPC_TARGET", "portfolio:50051")
PORTFOLIO_GRPC_TIMEOUT = float(os.getenv("PORTFOLIO_GRPC_TIMEOUT", "4.0"))


class PortfolioGrpcTransportError(Exception):
    """Errore tecnico / di rete / timeout verso il server gRPC di portfolio."""


class PortfolioGrpcRejectedError(Exception):
    """Ordine rifiutato dalla logica di business di portfolio."""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


def apply_order_via_grpc(
    *,
    user_id: int,
    symbol: str,
    side: str,
    quantity: int,
    price: float,
) -> dict:
    request = portfolio_pb2.ApplyOrderRequest(
        user_id=user_id,
        symbol=symbol,
        side=side,
        quantity=quantity,
        price=price,
    )
    try:
        with grpc.insecure_channel(PORTFOLIO_GRPC_TARGET) as channel:
            stub = portfolio_pb2_grpc.PortfolioServiceStub(channel)
            reply = stub.ApplyOrder(request, timeout=PORTFOLIO_GRPC_TIMEOUT)
    except grpc.RpcError as exc:
        code = exc.code()
        details = exc.details() or "portfolio grpc call failed"
        if code in (
            grpc.StatusCode.UNAVAILABLE,
            grpc.StatusCode.DEADLINE_EXCEEDED,
            grpc.StatusCode.RESOURCE_EXHAUSTED,
        ):
            raise PortfolioGrpcTransportError(f"portfolio grpc {code.name.lower()}: {details}") from exc
        raise PortfolioGrpcTransportError(f"portfolio grpc error ({code.name}): {details}") from exc

    if not reply.accepted:
        raise PortfolioGrpcRejectedError(reply.reason or "order rejected by portfolio")

    return {
        "accepted": True,
        "cash_balance": reply.cash_balance,
    }