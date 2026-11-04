FROM mcr.microsoft.com/playwright:v1.56.1-noble@sha256:42f02d323c310069b4d54c94bd91a608966a486c3492c48ae0b1cea747ec5ca2
RUN npm install --prefix /opt/browser-tools playwright@1.56.1 pngjs@7.0.0
ENV NODE_PATH=/opt/browser-tools/node_modules
ENV PLAYWRIGHT_BROWSERS_PATH=/ms-playwright
COPY support-console /work/support-console
WORKDIR /work/support-console
