FROM mcr.microsoft.com/playwright/python:v1.55.0-noble@sha256:f48dffadeef431c469ddb4d3325abaa084a855cc2ef7c89c9c44537acca23a2b
RUN pip install --no-cache-dir fonttools==4.60.1 Brotli==1.1.0 playwright==1.55.0 Pillow==11.3.0 greenlet==3.5.6 pyee==13.0.1 typing_extensions==4.16.0
COPY catalogue /home/publisher/catalogue
WORKDIR /home/publisher/catalogue
