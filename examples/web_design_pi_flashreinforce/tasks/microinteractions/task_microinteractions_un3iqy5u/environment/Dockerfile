FROM mcr.microsoft.com/playwright:v1.56.1-noble@sha256:42f02d323c310069b4d54c94bd91a608966a486c3492c48ae0b1cea747ec5ca2
RUN npm install --prefix /opt/browser --ignore-scripts --no-audit --no-fund playwright@1.56.1
ENV NODE_PATH=/opt/browser/node_modules
ENV PLAYWRIGHT_BROWSERS_PATH=/ms-playwright
COPY app /app/fieldline
WORKDIR /app/fieldline
