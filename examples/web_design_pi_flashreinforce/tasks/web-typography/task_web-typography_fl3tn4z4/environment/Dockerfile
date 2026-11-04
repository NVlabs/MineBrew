FROM mcr.microsoft.com/playwright/python:v1.56.0-noble@sha256:508b37a524219d210a67a7190beb079efda72553e0dcb9ef21d4dae8f8a7686b
RUN pip install --no-cache-dir fonttools==4.60.1 Brotli==1.1.0 playwright==1.56.0 Pillow==12.0.0 pyee==13.0.0 greenlet==3.2.4 typing_extensions==4.15.0
COPY catalog /home/shop/catalog
WORKDIR /home/shop/catalog
RUN python scripts/build.py
