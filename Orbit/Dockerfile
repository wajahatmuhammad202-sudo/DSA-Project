FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PORT=8000 DB_PATH=/data/orbit.sqlite3
WORKDIR /app
COPY requirements.txt .
RUN python -m pip install --no-cache-dir -r requirements.txt && python -m pip check
RUN groupadd -g 10001 orbit && useradd --uid 10001 -g orbit -M orbit && mkdir /data && chown orbit:orbit /data
COPY --chown=orbit:orbit *.py ./
COPY --chown=orbit:orbit dsa/ dsa/
COPY --chown=orbit:orbit static/ static/
USER orbit
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 CMD python -c "import os,urllib.request; urllib.request.urlopen('http://127.0.0.1:'+os.environ['PORT']+'/health',timeout=3)"
CMD ["sh","-c","exec python -m uvicorn main:app --host 0.0.0.0 --port \"$PORT\" --workers 1 --no-access-log --ws-max-size 32768"]
