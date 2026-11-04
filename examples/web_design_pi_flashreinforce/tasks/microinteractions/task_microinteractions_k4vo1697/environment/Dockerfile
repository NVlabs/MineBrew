FROM mcr.microsoft.com/playwright:v1.51.1-noble@sha256:daa1690ea366d2d6b52ea085a59a221a6e954cd9d9c13c89bd7eccb0673e8961
RUN npm install --prefix /opt/browser playwright@1.51.1 --no-audit --no-fund
ENV NODE_PATH=/opt/browser/node_modules
COPY app/ /app/
WORKDIR /app
CMD ["node", "server.mjs"]
