FROM mcr.microsoft.com/playwright:v1.56.1-noble@sha256:42f02d323c310069b4d54c94bd91a608966a486c3492c48ae0b1cea747ec5ca2
ENV NEXT_TELEMETRY_DISABLED=1
WORKDIR /opt/browser
COPY tooling/package.json tooling/package-lock.json ./
RUN npm ci --no-audit --no-fund
WORKDIR /app/signal-archive
COPY signal-archive/package.json signal-archive/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY signal-archive/ ./
EXPOSE 3000
CMD ["npm", "run", "dev"]
