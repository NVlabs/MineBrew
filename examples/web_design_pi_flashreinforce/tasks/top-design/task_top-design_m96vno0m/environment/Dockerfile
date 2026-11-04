FROM mcr.microsoft.com/playwright:v1.56.1-noble@sha256:42f02d323c310069b4d54c94bd91a608966a486c3492c48ae0b1cea747ec5ca2
WORKDIR /opt/browser-tools
RUN npm init -y && npm install --save-exact playwright@1.56.1 --no-audit --no-fund
ENV NODE_PATH=/opt/browser-tools/node_modules
ENV PATH="/opt/browser-tools/node_modules/.bin:${PATH}"
COPY vendor/river-node-modules.tar.gz /opt/vendor/river-node-modules.tar.gz
COPY river-story /work/river-story
WORKDIR /work/river-story
RUN tar -xzf /opt/vendor/river-node-modules.tar.gz && rm /opt/vendor/river-node-modules.tar.gz
EXPOSE 5173
CMD ["bash"]
