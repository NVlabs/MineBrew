FROM mcr.microsoft.com/playwright:v1.51.1-noble@sha256:daa1690ea366d2d6b52ea085a59a221a6e954cd9d9c13c89bd7eccb0673e8961
ENV DEBIAN_FRONTEND=noninteractive
WORKDIR /home/gallery/exhibition
COPY exhibition/package.json exhibition/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY exhibition/ ./
ENV PLAYWRIGHT_BROWSERS_PATH=/ms-playwright
