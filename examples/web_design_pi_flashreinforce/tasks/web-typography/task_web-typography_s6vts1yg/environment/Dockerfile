FROM mcr.microsoft.com/playwright:v1.56.1-noble@sha256:42f02d323c310069b4d54c94bd91a608966a486c3492c48ae0b1cea747ec5ca2
COPY browser-tools/ /opt/browser-tools/
RUN cd /opt/browser-tools && npm ci --omit=dev --ignore-scripts
ENV NODE_PATH=/opt/browser-tools/node_modules
COPY journal/ /home/editor/lantern/
WORKDIR /home/editor/lantern
