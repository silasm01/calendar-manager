FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    CALMANAGE_CONFIG=/config/config.yaml \
    CALMANAGE_DATABASE_URL=sqlite:////data/calmanage.db

WORKDIR /app
COPY pyproject.toml README.md ./
COPY src ./src
RUN pip install . && useradd --create-home --uid 1000 calmanage \
    && mkdir -p /data /config && chown calmanage /data

USER calmanage
VOLUME ["/data"]
EXPOSE 8000

HEALTHCHECK --interval=60s --timeout=5s CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/health').status==200 else 1)"

CMD ["calmanage", "serve", "--host", "0.0.0.0", "--port", "8000"]
