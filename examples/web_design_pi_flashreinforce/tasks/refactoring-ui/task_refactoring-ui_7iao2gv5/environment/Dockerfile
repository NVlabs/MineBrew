FROM mcr.microsoft.com/playwright/python:v1.51.0-noble@sha256:a7d74e5d10e9a25b9c95cec1d702bdaa83a616e9c57b0c3f08e384c223da95df
RUN pip install --no-cache-dir playwright==1.51.0 lxml==5.3.1 cssselect==1.3.0
COPY checkout-preview/ /home/morgan/checkout-preview/
WORKDIR /home/morgan/checkout-preview
