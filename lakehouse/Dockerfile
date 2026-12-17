FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends openjdk-21-jre-headless procps \
    && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir pyspark==3.5.3 delta-spark==3.2.1 "psycopg[binary]==3.2.3"
WORKDIR /job
COPY *.py ./
CMD ["python", "pipeline.py", "all"]
