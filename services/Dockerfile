# One image recipe for every Python microservice.
# Build context = ./services ; pick the service with --build-arg SERVICE=orders
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

ARG SERVICE
ENV SERVICE=${SERVICE}
COPY common ./common
COPY ${SERVICE} ./${SERVICE}

RUN useradd --create-home app
USER app

EXPOSE 8000
CMD ["sh", "-c", "uvicorn ${SERVICE}.main:app --host 0.0.0.0 --port 8000"]
