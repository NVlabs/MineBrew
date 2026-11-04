FROM node:22.14.0-bookworm@sha256:6262828fe62bf3693541252c63c09097d7a0958b5285472190199d3b8123737c
WORKDIR /app/recipe-board
COPY recipe-board/package.json recipe-board/package-lock.json ./
RUN npm ci --ignore-scripts && npx playwright install --with-deps chromium
COPY recipe-board/ ./
ENV PORT=3000
CMD ["bash"]
