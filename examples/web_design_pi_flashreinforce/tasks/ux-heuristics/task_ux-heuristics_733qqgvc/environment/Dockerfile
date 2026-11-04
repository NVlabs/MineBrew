FROM mcr.microsoft.com/playwright:v1.51.1-noble@sha256:daa1690ea366d2d6b52ea085a59a221a6e954cd9d9c13c89bd7eccb0673e8961
COPY browser-tools/package*.json /opt/browser-tools/
RUN cd /opt/browser-tools && npm ci --ignore-scripts --no-audit --no-fund
ENV NODE_PATH=/opt/browser-tools/node_modules
ENV PLAYWRIGHT_BROWSERS_PATH=/ms-playwright
COPY fielddesk /app/fielddesk
WORKDIR /app/fielddesk
EXPOSE 4173
CMD ["npm", "start"]
