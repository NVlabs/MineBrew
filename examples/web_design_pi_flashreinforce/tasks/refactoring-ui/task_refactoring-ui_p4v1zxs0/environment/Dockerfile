FROM mcr.microsoft.com/playwright:v1.56.1-noble@sha256:42f02d323c310069b4d54c94bd91a608966a486c3492c48ae0b1cea747ec5ca2
RUN npm install --prefix /opt/reader-tools --omit=dev --save-exact playwright@1.56.1
ENV NODE_PATH=/opt/reader-tools/node_modules
WORKDIR /work/relay-docs
COPY site/ ./
