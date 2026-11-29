# Playwright's own image has Chromium and its system libraries.
FROM mcr.microsoft.com/playwright/python:v1.49.1-noble

ENV PYTHONUNBUFFERED=1 SCRAPER_DATA_DIR=/data
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY calmanage_scraper ./calmanage_scraper
# The Playwright image already has the user "pwuser" (UID 1001). Use it,
# and only make it if a future image does not have it.
RUN (id pwuser >/dev/null 2>&1 || useradd --create-home pwuser) \
    && mkdir -p /data && chown pwuser /data
USER pwuser
VOLUME ["/data"]
EXPOSE 8080
HEALTHCHECK --interval=60s --timeout=5s CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8080/health').status==200 else 1)"
CMD ["python", "-m", "calmanage_scraper"]
