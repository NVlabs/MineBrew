FROM mcr.microsoft.com/playwright:v1.56.1-noble@sha256:42f02d323c310069b4d54c94bd91a608966a486c3492c48ae0b1cea747ec5ca2
ENV ASTRO_TELEMETRY_DISABLED=1
WORKDIR /app/studio
COPY studio/package.json studio/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY studio/ ./
EXPOSE 4321
CMD ["npm", "run", "dev"]
