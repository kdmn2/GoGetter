# ---- build lgogdownloader from its release tag ----
FROM debian:trixie-slim AS lgog
ARG LGOG_VERSION=v3.21
RUN apt-get update && apt-get install -y --no-install-recommends \
      build-essential cmake ninja-build pkg-config git ca-certificates \
      libcurl4-openssl-dev libboost-regex-dev libboost-date-time-dev libboost-system-dev \
      libboost-filesystem-dev libboost-program-options-dev libboost-iostreams-dev \
      libjsoncpp-dev librhash-dev libtinyxml2-dev libtidy-dev zlib1g-dev \
 && git clone --depth 1 --branch "$LGOG_VERSION" https://github.com/Sude-/lgogdownloader /src \
 && cmake -S /src -B /build -GNinja -DCMAKE_BUILD_TYPE=Release -DCMAKE_INSTALL_PREFIX=/usr \
 && ninja -C /build && strip /build/lgogdownloader \
 && mkdir /out && cp /build/lgogdownloader /out/ \
 && dpkg-query -S $(ldd /out/lgogdownloader | awk '$3 ~ /^\// {print $3}' | xargs -n1 basename | sed 's/^/*\//') \
      | cut -d: -f1 | sort -u | grep -v -- '-dev$' > /out/packages

# ---- runtime ----
FROM debian:trixie-slim
COPY --from=lgog /out/ /opt/lgog/
RUN apt-get update \
 && apt-get install -y --no-install-recommends python3 python3-venv ca-certificates tzdata tini util-linux \
      $(cat /opt/lgog/packages) \
 && mv /opt/lgog/lgogdownloader /usr/local/bin/ && rm -rf /opt/lgog /var/lib/apt/lists/* \
 && lgogdownloader --version
COPY requirements.txt /srv/
RUN python3 -m venv /venv && /venv/bin/pip install --no-cache-dir -r /srv/requirements.txt
WORKDIR /srv
COPY app ./app
COPY demo ./demo
COPY entrypoint.sh /entrypoint.sh
ENV CONFIG_DIR=/config DOWNLOAD_DIR=/downloads PORT=8080 PUID=1000 PGID=1000 \
    PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PATH=/venv/bin:/usr/local/bin:/usr/bin:/bin
VOLUME ["/config", "/downloads"]
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=5s --start-period=60s \
  CMD python3 -c "import os,urllib.request as u; u.urlopen('http://127.0.0.1:'+os.environ['PORT']+'/api/health', timeout=4)"
STOPSIGNAL SIGTERM
ENTRYPOINT ["/usr/bin/tini", "--", "/entrypoint.sh"]
