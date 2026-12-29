# Stage 1: Build React + Leaflet PWA
FROM node:22-alpine AS frontend-builder
WORKDIR /app/frontend
COPY frontend/package*.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

# Stage 2: Python FastAPI + Google Earth Engine + Random Forest
FROM python:3.12-slim
WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PORT=8080

COPY backend/requirements.txt ./backend/requirements.txt
COPY backend/pyproject.toml ./backend/pyproject.toml
COPY backend/src ./backend/src

RUN pip install --no-cache-dir --upgrade pip \
    && pip install --no-cache-dir -r backend/requirements.txt \
    && pip install --no-cache-dir -e backend

COPY --from=frontend-builder /app/frontend/dist ./frontend/dist
COPY data ./data

EXPOSE 8080
CMD ["sh", "-c", "uvicorn wildfire.api:app --host 0.0.0.0 --port ${PORT:-8080}"]
