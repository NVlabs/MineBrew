FROM mcr.microsoft.com/playwright:v1.56.1-noble@sha256:42f02d323c310069b4d54c94bd91a608966a486c3492c48ae0b1cea747ec5ca2
ENV PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD=1
COPY folio /app/folio
WORKDIR /app/folio
RUN npm ci --ignore-scripts
