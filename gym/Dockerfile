FROM python:3.12-alpine
ARG BUILD_VERSION=dev
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 DATA_DIR=/data GYM_VERSION=${BUILD_VERSION}
COPY requirements.txt /tmp/requirements.txt
RUN apk add --no-cache tzdata && pip install --no-cache-dir -r /tmp/requirements.txt
COPY app /srv/app
WORKDIR /srv
EXPOSE 8099
HEALTHCHECK --interval=60s --timeout=5s CMD wget -qO- http://127.0.0.1:8099/healthz || exit 1
CMD ["python", "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8099", "--proxy-headers", "--forwarded-allow-ips", "*"]
LABEL io.hass.type="addon" io.hass.arch="aarch64" io.hass.version="${BUILD_VERSION}" \
      org.opencontainers.image.source="https://github.com/filipe-oliveiraa/gym-tracker"
