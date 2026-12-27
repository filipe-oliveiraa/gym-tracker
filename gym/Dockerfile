# The food catalogue becomes a search index here, on the build machine (a SQLite file works on any processor)
FROM --platform=$BUILDPLATFORM python:3.12-alpine AS catalog
COPY app /srv/app
RUN cd /srv && python -m app.foodsearch build /catalog.db

FROM python:3.12-alpine
ARG BUILD_VERSION=dev
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 DATA_DIR=/data GYM_VERSION=${BUILD_VERSION}
COPY requirements.txt /tmp/requirements.txt
RUN apk add --no-cache tzdata jq tailscale && pip install --no-cache-dir -r /tmp/requirements.txt
COPY app /srv/app
COPY --from=catalog /catalog.db /srv/catalog.db
COPY run.sh /run.sh
WORKDIR /srv
EXPOSE 8099
HEALTHCHECK --interval=60s --timeout=5s CMD wget -qO- http://127.0.0.1:8099/healthz || exit 1
CMD ["/run.sh"]
LABEL io.hass.type="addon" io.hass.arch="aarch64" io.hass.version="${BUILD_VERSION}" \
      org.opencontainers.image.source="https://github.com/filipe-oliveiraa/gym-tracker"
