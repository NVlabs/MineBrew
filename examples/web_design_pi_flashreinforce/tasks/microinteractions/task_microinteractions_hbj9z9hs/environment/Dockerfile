FROM mcr.microsoft.com/playwright:v1.56.1-noble@sha256:42f02d323c310069b4d54c94bd91a608966a486c3492c48ae0b1cea747ec5ca2
RUN mkdir -p /opt/tooling && cd /opt/tooling && npm init -y && npm install --save-exact playwright@1.56.1
ENV NODE_PATH=/opt/tooling/node_modules
COPY asset-desk /work/asset-desk
WORKDIR /work/asset-desk
CMD ["node", "server.cjs"]
