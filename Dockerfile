FROM python:3.12-slim

WORKDIR /app
COPY . .
RUN pip install --no-cache-dir .

ENV AGENDA_ENV=production AGENDA_DB=/data/agenda-cultural.sqlite
VOLUME ["/data"]
EXPOSE 8000

CMD ["uvicorn", "event_indexer.api:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "2"]
