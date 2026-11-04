FROM mcr.microsoft.com/playwright:v1.51.1-noble@sha256:daa1690ea366d2d6b52ea085a59a221a6e954cd9d9c13c89bd7eccb0673e8961
ENV PLAYWRIGHT_BROWSERS_PATH=/ms-playwright
WORKDIR /home/mara/portfolio
COPY portfolio/package.json portfolio/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY portfolio/ ./
EXPOSE 5173
CMD ["bash"]
