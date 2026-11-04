FROM mcr.microsoft.com/playwright/python:v1.51.0-noble@sha256:a7d74e5d10e9a25b9c95cec1d702bdaa83a616e9c57b0c3f08e384c223da95df
ENV PIP_DISABLE_PIP_VERSION_CHECK=1 PYTHONDONTWRITEBYTECODE=1
RUN pip install --no-cache-dir playwright==1.51.0 greenlet==3.5.6 pyee==12.1.1 typing-extensions==4.16.0
COPY audit-tools/ /opt/audit-tools/
COPY lesson/ /home/maya/bench-handoff/
WORKDIR /home/maya/bench-handoff
