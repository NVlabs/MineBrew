FROM python:3.12.8-slim-bookworm@sha256:8859bd6ca943079262c27e38b7119cdacede77c463139a15651dd340087a6cc9
RUN pip install --no-cache-dir playwright==1.51.0 beautifulsoup4==4.13.3 soupsieve==2.6 pyee==12.1.1 greenlet==3.5.6 typing_extensions==4.16.0 && python -m playwright install --with-deps chromium
ENV PYTHONUNBUFFERED=1
WORKDIR /work/inventory
COPY inventory/ /work/inventory/
CMD ["bash"]
