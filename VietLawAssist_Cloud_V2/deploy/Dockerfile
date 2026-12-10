# =============================================================================
# VietLawAssist Cloud V2 — Multi-Stage Production Dockerfile
# Stage 1: Build Vite + React + TypeScript Frontend (dist/)
# Stage 2: FastAPI (--workers 1) + RAG V2 + Neuro-Symbolic V2
# =============================================================================

FROM node:20.18.1-alpine3.20 AS frontend-builder

WORKDIR /build/frontend

COPY VietLawAssist_Cloud_V2/frontend/package.json VietLawAssist_Cloud_V2/frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund

COPY VietLawAssist_Cloud_V2/frontend/ ./
RUN npm run build


FROM python:3.11.11-slim-bookworm AS backend-runtime

ARG INSTALL_NEURAL=0

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app \
    VIETLAW_V2_DB_PATH=/data/corpus/vietlaw_v2.db \
    VIETLAW_DENSE_INDEX_DIR=/data/corpus/indices \
    VIETLAW_SESSIONS_DB_PATH=/data/sessions/sessions.db \
    VIETLAW_FRONTEND_DIST_DIR=/app/VietLawAssist_Cloud_V2/frontend/dist \
    VLLM_BASE_URL=http://vllm:8000/v1 \
    VLLM_MODEL=Qwen/Qwen2.5-7B-Instruct-AWQ \
    VIETLAW_LOAD_NEURAL_MODELS=0

RUN apt-get update && apt-get install -y --no-install-recommends \
    curl \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY VietLawAssist_Cloud_V2/deploy/requirements-backend.txt /tmp/requirements-backend.txt
RUN pip install --no-cache-dir -r /tmp/requirements-backend.txt \
    && if [ "$INSTALL_NEURAL" = "1" ]; then \
        pip install --no-cache-dir torch==2.5.1 FlagEmbedding==1.3.3 sentence-transformers==3.3.1; \
    fi \
    && rm -f /tmp/requirements-backend.txt

COPY VietLawAssist_Cloud_V2/__init__.py /app/VietLawAssist_Cloud_V2/__init__.py
COPY VietLawAssist_Cloud_V2/contracts /app/VietLawAssist_Cloud_V2/contracts
COPY VietLawAssist_Cloud_V2/data/__init__.py VietLawAssist_Cloud_V2/data/text_norm.py /app/VietLawAssist_Cloud_V2/data/
COPY VietLawAssist_Cloud_V2/rag /app/VietLawAssist_Cloud_V2/rag
COPY VietLawAssist_Cloud_V2/symbolic /app/VietLawAssist_Cloud_V2/symbolic
COPY VietLawAssist_Cloud_V2/backend /app/VietLawAssist_Cloud_V2/backend
COPY --from=frontend-builder /build/frontend/dist /app/VietLawAssist_Cloud_V2/frontend/dist

RUN mkdir -p /data/corpus \
    && install -d -m 0700 -o 10001 -g 10001 /data/sessions

EXPOSE 8012

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD curl -fsS http://127.0.0.1:8012/health/live || exit 1

CMD ["uvicorn", "VietLawAssist_Cloud_V2.backend.app:app", "--host", "0.0.0.0", "--port", "8012", "--workers", "1"]
