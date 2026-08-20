FROM odoo:17.0

USER root
RUN apt-get update && apt-get install -y --no-install-recommends \
    libnspr4 \
    libnss3 \
    libxss1 \
    libasound2 \
    libatk-bridge2.0-0 \
    libgtk-3-0 \
    libxcomposite1 \
    libxrandr2 \
    libxdamage1 \
    libxkbcommon0 \
    libgbm1 \
    libpango-1.0-0 \
    libcups2 \
    libdrm2 \
    && rm -rf /var/lib/apt/lists/*

RUN mkdir -p /var/log/odoo \
    && chown odoo:odoo /var/log/odoo

RUN pip3 install --no-cache-dir --break-system-packages \
    rapidfuzz==3.9.6 \
    beautifulsoup4==4.12.3 \
    requests==2.32.3 \
    || pip3 install --no-cache-dir \
    rapidfuzz==3.9.6 \
    beautifulsoup4==4.12.3 \
    requests==2.32.3
USER odoo
