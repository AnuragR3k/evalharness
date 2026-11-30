# Production notes

Short notes for running evalharness beyond `docker compose up`.

## Database: move off the shared SQLite file

The compose file points both services at
`sqlite+aiosqlite:///./data/evalharness.db` on a shared volume. That is fine for
a single host, but SQLite does not scale to multiple app processes or hosts.
Set `EH_DATABASE_URL` to a SQLAlchemy Postgres URL instead, for example:

```bash
EH_DATABASE_URL=postgresql+asyncpg://eh_user:PASSWORD@db.internal:5432/evalharness
```

Add `asyncpg` to the project dependencies (it is not declared yet) and run the
schema migrations before starting the API. The API and every worker must point
at the same URL; the `/app/data` volume is then only needed for local files.

## Run the worker as a systemd service

Run the worker as a long-lived process next to the API (or on a separate host):

```ini
# /etc/systemd/system/evalharness-worker.service
[Unit]
Description=evalharness worker
After=network.target

[Service]
Type=simple
User=evalharness
WorkingDirectory=/opt/evalharness
EnvironmentFile=/opt/evalharness/.env
ExecStart=/opt/evalharness/.venv/bin/python -m evalharness worker
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
```

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now evalharness-worker
journalctl -u evalharness-worker -f
```

Keep `EH_API_TOKEN`, judge credentials and `EH_DATABASE_URL` in the
`EnvironmentFile` (mode `0600`), not in the unit file. Start several units with
different `RestartSec` values if you need more throughput.

## Bind to localhost and put a reverse proxy in front

Do not expose Uvicorn directly. Bind it to loopback, then terminate TLS in Nginx
(or another reverse proxy) and forward to it:

```bash
python -m evalharness api --host 127.0.0.1 --port 8000
```

```nginx
server {
    listen 443 ssl;
    server_name evalharness.example.com;

    location / {
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }
}
```

In Docker, replace `--host` with `EH_HOST=127.0.0.1` and publish the port only
on the loopback interface in compose (`127.0.0.1:8000:8000`). Terminate TLS at
the proxy and require a valid `EH_API_TOKEN` on every proxied request.

## Container assumptions

- The final image runs as UID/GID 10001 and writes only to `/app/data`.
- The image installs the project into `/opt/venv` with `pip install .`; no dev
  extra and no editable install are present at runtime.
- Compliance JSON paths default to `config/*.json` relative to `/app`. Mount a
  directory there if those files are shipped separately from the Python package.
- The healthcheck calls `GET /health` and expects HTTP 200. It will report
  unhealthy until that endpoint exists in the API.
