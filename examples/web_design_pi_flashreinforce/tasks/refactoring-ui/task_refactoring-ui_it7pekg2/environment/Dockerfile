FROM mcr.microsoft.com/playwright:v1.56.1-noble@sha256:42f02d323c310069b4d54c94bd91a608966a486c3492c48ae0b1cea747ec5ca2
RUN mkdir -p /opt/browser-tools && cd /opt/browser-tools && npm init -y && npm install --save-exact playwright@1.56.1 pngjs@7.0.0
ENV NODE_PATH=/opt/browser-tools/node_modules
COPY studio /home/studio/catalog
WORKDIR /home/studio/catalog
CMD ["bash"]
