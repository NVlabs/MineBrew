FROM python:3.12.7-slim-bookworm@sha256:1c44018d7eb40488f29e7c6ad4991d3200507e14dca71b94fe61011815e98155 AS python-runtime
FROM mcr.microsoft.com/playwright:v1.56.1-noble@sha256:42f02d323c310069b4d54c94bd91a608966a486c3492c48ae0b1cea747ec5ca2
COPY --from=python-runtime /usr/local/ /usr/local/
RUN ldconfig \
    && npm install --prefix /opt/browser playwright@1.56.1 \
    && python3 -m pip install --no-cache-dir 'fonttools[woff]==4.60.1' 'brotli==1.1.0' 'zopfli==0.4.3'
COPY dashboard/ /home/learner/fieldwork/
WORKDIR /home/learner/fieldwork
