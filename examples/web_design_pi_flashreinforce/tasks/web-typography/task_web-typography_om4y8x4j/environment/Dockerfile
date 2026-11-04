FROM mcr.microsoft.com/playwright/python:v1.51.0-noble@sha256:a7d74e5d10e9a25b9c95cec1d702bdaa83a616e9c57b0c3f08e384c223da95df
ENV PYTHONDONTWRITEBYTECODE=1 PIP_DISABLE_PIP_VERSION_CHECK=1
RUN pip install --no-cache-dir playwright==1.51.0 fonttools==4.56.0 brotli==1.1.0 uharfbuzz==0.48.0 pillow==11.1.0 greenlet==3.1.1 pyee==12.1.1 typing_extensions==4.12.2
COPY ledger-demo /home/developer/ledger-demo
WORKDIR /home/developer/ledger-demo
