FROM python:3.12-slim
WORKDIR /app
COPY backend/requirements.txt /app/backend/requirements.txt
RUN pip install --no-cache-dir -r backend/requirements.txt
COPY backend /app/backend
COPY frontend /app/frontend
COPY docs/b0/legacy-table-schema.json /app/docs/b0/legacy-table-schema.json
COPY data_store.py /app/data_store.py
RUN useradd --uid 10001 --create-home service && mkdir /data && chown service:service /data
USER service
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 DATA_ROOT=/data
CMD ["uvicorn", "backend.app.main:app", "--host", "0.0.0.0", "--port", "8000"]
