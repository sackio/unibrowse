# The recorder image: the drover worker plus ffmpeg and the packages the episode scripts import.
#   docker build -t drover-rec:2026-11-22 -f drover/rec/Dockerfile drover/rec
FROM 192.168.1.168:32000/drover/worker:2026-10-26re
USER root
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg python3-pip libxtst6 libx11-6 \
 && pip3 install --no-cache-dir --break-system-packages google-auth requests numpy pillow openpyxl reportlab && rm -rf /var/lib/apt/lists/*
