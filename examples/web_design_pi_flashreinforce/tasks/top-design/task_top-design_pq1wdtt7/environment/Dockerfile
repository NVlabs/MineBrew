FROM mcr.microsoft.com/playwright:v1.51.1-noble@sha256:daa1690ea366d2d6b52ea085a59a221a6e954cd9d9c13c89bd7eccb0673e8961
WORKDIR /home/mara/kiln-house
COPY site/package.json site/package-lock.json ./
RUN npm ci --ignore-scripts
COPY site/ ./
ENV PLAYWRIGHT_BROWSERS_PATH=/ms-playwright
CMD ["bash"]
