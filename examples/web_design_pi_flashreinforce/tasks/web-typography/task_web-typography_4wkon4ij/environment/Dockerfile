FROM mcr.microsoft.com/playwright:v1.51.1-noble@sha256:daa1690ea366d2d6b52ea085a59a221a6e954cd9d9c13c89bd7eccb0673e8961
ENV PLAYWRIGHT_BROWSERS_PATH=/ms-playwright
RUN mkdir -p /opt/browser && cd /opt/browser && npm init -y && npm install --save-exact playwright@1.51.1
ENV NODE_PATH=/opt/browser/node_modules
WORKDIR /work/story-gallery
COPY app/ /work/story-gallery/
CMD ["node", "server.cjs"]
