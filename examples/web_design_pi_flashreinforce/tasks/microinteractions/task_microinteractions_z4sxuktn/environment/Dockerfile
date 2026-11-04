FROM mcr.microsoft.com/playwright:v1.56.1-noble@sha256:42f02d323c310069b4d54c94bd91a608966a486c3492c48ae0b1cea747ec5ca2
WORKDIR /opt/browser
COPY workshop/package*.json ./
RUN npm ci --ignore-scripts
ENV PLAYWRIGHT_MODULE=/opt/browser/node_modules/playwright/index.mjs
WORKDIR /app
COPY workshop/ ./
RUN ln -s /opt/browser/node_modules /app/node_modules
ENV PORT=4173
CMD ["npm", "start"]
