FROM mcr.microsoft.com/playwright/python:v1.49.1-noble@sha256:209deb0d8f0ba01f66a06d9a96b7ba9fdf14e4f33619abe03f9e6430192e3c2c
ENV PYTHONDONTWRITEBYTECODE=1 PIP_DISABLE_PIP_VERSION_CHECK=1
COPY requirements.txt /tmp/portal-requirements.txt
RUN pip install --no-cache-dir -r /tmp/portal-requirements.txt
COPY portal /work/harbour-portal
WORKDIR /work/harbour-portal
