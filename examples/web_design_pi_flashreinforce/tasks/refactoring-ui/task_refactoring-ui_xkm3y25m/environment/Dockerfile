FROM mcr.microsoft.com/playwright:v1.56.1-noble@sha256:42f02d323c310069b4d54c94bd91a608966a486c3492c48ae0b1cea747ec5ca2
WORKDIR /app/gallery
COPY gallery/package.json gallery/package-lock.json ./
RUN npm ci --ignore-scripts --no-audit --no-fund
COPY gallery/ ./
ENV NODE_PATH=/app/gallery/node_modules
ENV PLAYWRIGHT_BROWSERS_PATH=/ms-playwright
CMD ["bash"]
