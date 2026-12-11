FROM python:3.12-slim

WORKDIR /app

COPY services/portfolio/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY services/portfolio/app ./app

# Usa "COPY proto/portfolio.proto ..." se è in ./proto/, oppure "COPY portfolio.proto ..." se è nella root
COPY proto/portfolio.proto /tmp/proto/portfolio.proto
RUN mkdir -p /app/app && \
    python -m grpc_tools.protoc \
      -I /tmp/proto \
      --python_out=/app/app \
      --grpc_python_out=/app/app \
      /tmp/proto/portfolio.proto && \
    sed -i 's/^import portfolio_pb2 as portfolio__pb2/from . import portfolio_pb2 as portfolio__pb2/' /app/app/portfolio_pb2_grpc.py && \
    rm -rf /tmp/proto

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]