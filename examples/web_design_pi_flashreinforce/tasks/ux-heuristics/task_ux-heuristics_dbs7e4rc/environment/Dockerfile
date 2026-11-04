FROM mcr.microsoft.com/playwright/python:v1.51.0-noble@sha256:a7d74e5d10e9a25b9c95cec1d702bdaa83a616e9c57b0c3f08e384c223da95df
RUN pip install --no-cache-dir playwright==1.51.0 pyee==12.1.1 greenlet==3.1.1 typing_extensions==4.12.2
WORKDIR /workspace/volunteer-app
COPY volunteer-app/ /workspace/volunteer-app/
ENV PYTHONUNBUFFERED=1
CMD ["python3", "server.py"]
