FROM python:3.12-slim
RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg tzdata \
    && rm -rf /var/lib/apt/lists/* \
    && pip install --no-cache-dir numpy pillow
WORKDIR /app
COPY monitor.py .
ENTRYPOINT ["python", "monitor.py"]
CMD ["run"]
