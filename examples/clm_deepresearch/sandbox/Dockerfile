# The sandbox of every task: a shell, ripgrep, and the two commands that read the document collection.
FROM python:3.12-slim
RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates curl git ripgrep \
    && rm -rf /var/lib/apt/lists/*
COPY search browse /usr/local/bin/
RUN chmod 755 /usr/local/bin/search /usr/local/bin/browse
WORKDIR /workspace
