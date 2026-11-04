FROM mcr.microsoft.com/playwright:v1.51.1-noble@sha256:daa1690ea366d2d6b52ea085a59a221a6e954cd9d9c13c89bd7eccb0673e8961
WORKDIR /app/planner
COPY planner/ ./
RUN npm ci --ignore-scripts && chmod -R a+rwX /app/planner
ENV PLAYWRIGHT_BROWSERS_PATH=/ms-playwright
CMD ["bash"]
