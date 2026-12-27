FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /srv/backend
COPY backend/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY backend/ /srv/backend/
COPY registers/ /srv/registers/
RUN useradd -r -u 10001 praana && chown -R praana /srv
USER praana
EXPOSE 8000
# Migrations run explicitly (see docs/INSTALL.md); the API never auto-seeds.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers"]
