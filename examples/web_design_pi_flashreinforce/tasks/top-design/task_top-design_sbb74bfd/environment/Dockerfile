FROM mcr.microsoft.com/playwright/python:v1.51.0-noble@sha256:a7d74e5d10e9a25b9c95cec1d702bdaa83a616e9c57b0c3f08e384c223da95df
RUN pip install --no-cache-dir playwright==1.51.0 pyee==12.1.1 greenlet==3.1.1 typing-extensions==4.12.2
WORKDIR /home/producer/maritime
COPY maritime/ ./
RUN chmod -R a-w prototypes assets vendor collection.json brief.md estimates.html README.md index.html
ENV PYTHONDONTWRITEBYTECODE=1
