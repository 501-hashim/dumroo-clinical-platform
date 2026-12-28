FROM node:22-bookworm-slim AS frontend-build
WORKDIR /build/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/src ./src
COPY frontend/public ./public
RUN npm run build

FROM python:3.12-slim-bookworm AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app/backend
WORKDIR /app
COPY backend/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt \
    && useradd --create-home --uid 10001 hexa
COPY --chown=hexa:hexa backend/ ./backend/
COPY --chown=hexa:hexa database/ ./database/
COPY --chown=hexa:hexa examples/unseen/ ./examples/unseen/
COPY --from=frontend-build --chown=hexa:hexa /build/frontend/public/ ./frontend/public/
USER hexa
EXPOSE 8000
CMD ["python", "-m", "uvicorn", "clinical_platform.api:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1", "--no-access-log"]
