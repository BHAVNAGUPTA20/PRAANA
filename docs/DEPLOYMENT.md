# Deployment

> Do not deploy for real patients until the governance items in `LIMITATIONS.md` §A and §D are closed. This configuration has been written but **not executed**: the build environment could not pull base images, because Docker Hub is not reachable under its network policy. The compose file was only checked for valid YAML. Test it in a staging environment first.

## Topology
```
Internet ──TLS──▶ reverse proxy (nginx/Caddy/ALB, HSTS)
                    ├── /            → web (nginx serving the static PWA, :8080)
                    └── /api/        → api (uvicorn FastAPI, :8000)
api ──▶ db (PostgreSQL 16, encrypted volume, daily backups, hosted in India)
```
Serving the web app and the API from one origin avoids CORS problems and lets the service worker cache the emergency card.

## Steps
```bash
cp infra/.env.example infra/.env     # fill every REQUIRED value; keep this file out of version control
docker compose -f infra/docker-compose.yml --env-file infra/.env build
docker compose -f infra/docker-compose.yml --env-file infra/.env up -d db
docker compose -f infra/docker-compose.yml --env-file infra/.env run --rm migrate
docker compose -f infra/docker-compose.yml --env-file infra/.env run --rm api python -m app.seed reference
docker compose -f infra/docker-compose.yml --env-file infra/.env run --rm api python -m app.seed admin <admin-username>
docker compose -f infra/docker-compose.yml --env-file infra/.env up -d api web
```
Then configure the reverse proxy for TLS, and route `/api/` to `127.0.0.1:8000` and `/` to `127.0.0.1:8080`.

## Production checklist
- [ ] `PRAANA_ENV=production`. Start-up fails on a weak secret or the dev database credentials.
- [ ] Never run `python -m app.seed demo` against this database.
- [ ] TLS, HSTS and a tuned Content-Security-Policy at the proxy.
- [ ] Database: encryption at rest, least-privilege role, daily backups, a tested restore (TST-104).
- [ ] Log retention ≥180 days in India (CERT-In); time synchronised (NTP).
- [ ] Hospital emergency number and service hours configured.
- [ ] SMS/IVR vendor adapter built and contracted; channel secret rotated.
- [ ] Rules approved and activated by the governance lead (none are active by default).
- [ ] Privacy notice, education and emergency text approved; versions recorded.
- [ ] PIA, DPO contact, grievance process and breach process in place.
- [ ] Monitoring: `/api/v1/health`, error rates, escalation job, notification failures.

## Updates
Run migrations (`alembic upgrade head`) before starting a new API image. Rule changes are data, not code: they go through the governance lifecycle and need no redeploy.
