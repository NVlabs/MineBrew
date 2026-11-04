FROM mcr.microsoft.com/playwright:v1.51.1-noble@sha256:daa1690ea366d2d6b52ea085a59a221a6e954cd9d9c13c89bd7eccb0673e8961
ENV PLAYWRIGHT_BROWSERS_PATH=/ms-playwright
COPY vendor /opt/vendor
RUN mkdir -p /opt/browser-tools && cd /opt/browser-tools && npm init -y && npm install --offline --ignore-scripts --no-audit --no-fund /opt/vendor/playwright-core-1.51.1.tgz /opt/vendor/playwright-1.51.1.tgz /opt/vendor/gsap-3.12.7.tgz && rm -rf /opt/vendor
ENV NODE_PATH=/opt/browser-tools/node_modules
COPY site /workspace/low-tide
RUN cp /opt/browser-tools/node_modules/gsap/dist/gsap.min.js /workspace/low-tide/assets/gsap.min.js && cp /opt/browser-tools/node_modules/gsap/dist/CustomEase.min.js /workspace/low-tide/assets/CustomEase.min.js
WORKDIR /workspace/low-tide
