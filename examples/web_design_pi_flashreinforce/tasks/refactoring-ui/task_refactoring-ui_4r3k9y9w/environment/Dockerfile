FROM mcr.microsoft.com/playwright:v1.56.1-noble@sha256:42f02d323c310069b4d54c94bd91a608966a486c3492c48ae0b1cea747ec5ca2
WORKDIR /workspace/attachment-panel
COPY attachment-panel/ ./
RUN npm ci --include=dev --ignore-scripts
EXPOSE 4173
CMD ["npm", "start"]
