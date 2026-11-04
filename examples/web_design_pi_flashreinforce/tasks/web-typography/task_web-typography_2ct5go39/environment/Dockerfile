FROM mcr.microsoft.com/playwright:v1.56.1-noble@sha256:42f02d323c310069b4d54c94bd91a608966a486c3492c48ae0b1cea747ec5ca2
RUN npm install --global playwright@1.56.1
ENV NODE_PATH=/usr/lib/node_modules:/usr/local/lib/node_modules
ENV PLAYWRIGHT_BROWSERS_PATH=/ms-playwright
RUN printf '#!/bin/sh\nexec /ms-playwright/chromium-1194/chrome-linux/chrome --no-sandbox "$@"\n' > /usr/local/bin/chromium && chmod +x /usr/local/bin/chromium
COPY site/ /home/editor/alder-ward/
WORKDIR /home/editor/alder-ward
