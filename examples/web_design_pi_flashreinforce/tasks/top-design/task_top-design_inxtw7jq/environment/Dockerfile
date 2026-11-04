FROM mcr.microsoft.com/playwright:v1.51.1-noble@sha256:daa1690ea366d2d6b52ea085a59a221a6e954cd9d9c13c89bd7eccb0673e8961
RUN apt-get update && apt-get install -y --no-install-recommends python3=3.12.3-0ubuntu2.1 && rm -rf /var/lib/apt/lists/*
WORKDIR /work/relay
COPY relay/package.json relay/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY relay/ ./
RUN npm run build
ENV PLAYWRIGHT_BROWSERS_PATH=/ms-playwright
CMD ["bash"]
