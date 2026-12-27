# Run Orbit on a WebSocket host

## Local Docker check

Install Docker with Compose. Run `docker compose up --build` from the project root. Open [the app](http://127.0.0.1:8000) and [the health check](http://127.0.0.1:8000/health). Create a note. Run `docker compose restart`, then reload with the same browser. The note should remain in the named volume.

The image runs as UID 10001, reads PORT from the host and binds to 0.0.0.0. The default container port is 8000. Local Compose publishes it only on loopback.

## Example hosted setup on Render

Use a [web service](https://render.com/docs/web-services) with [WebSocket support](https://render.com/docs/websocket) and a [persistent disk](https://render.com/docs/disks). Check current prices before provisioning. A plan without durable storage can lose the SQLite database during a redeploy.

1. Put the Orbit source folder in a private Git repository. Verify that .env, databases, caches and .venv are excluded. If Orbit is a subfolder, select it as the service root.
2. Create a web service using the Docker runtime and the included Dockerfile. Keep the default start command, one worker and one instance. Set the health check path to `/health`. The image honors the platform's PORT automatically.
3. Mount a persistent disk at `/data`. UID 10001 must be able to create the database, journal and WAL files there. If permissions fail, provision a writable directory owned by that UID on the volume. Avoid world-writable permissions.
4. Configure the environment below. Copy the exact browser origin including HTTPS, without a route. If the host assigns a URL after creation, set APP_ORIGINS once you have the URL and redeploy.
5. Put the app behind private access controls before enabling a paid API key. A guest can otherwise use the server key. Keep credentials in host secrets. Do not place them in the Dockerfile, JavaScript or repository.
6. Open the HTTPS URL on your phone and desktop. Sign up on one device and sign in on the other. Send `/calc 6*7`, save a note and refresh. Verify a green status dot and HTTP 101 for `/ws` in browser developer tools. Restart the service and confirm the note is still there.

| Variable | Hosted example | Purpose |
| --- | --- | --- |
| APP_ORIGINS | https://your-service.onrender.com | Exact allowlist of browser origins. Separate multiple origins with commas. |
| SECURE_COOKIES | true | Send session cookies over HTTPS and disable the local development exception. |
| DB_PATH | /data/orbit.sqlite3 | Store database and WAL sidecars on the persistent volume. |
| GEMINI_API_KEY | Leave blank for local mode | Optional key stored as a server secret. |
| MODEL | gemini-2.5-flash | Replace with a compatible model available to the key. |

## Troubleshooting

- **Origin not allowed** usually means the scheme, hostname or port differs from APP_ORIGINS. Avoid wildcard origins. A custom domain needs its own entry.
- **Amber dot** indicates a socket connection attempt or HTTP fallback. Forward the WebSocket Upgrade and Connection headers, preserve the Origin header, and use a proxy idle timeout longer than a model turn.
- **Sign-in loop** can indicate disabled first-party cookies or a Secure cookie on plain HTTP. Use HTTPS on a hosted service.
- **Quota or model error** means the request could not finish. Check the provider console and model availability. Try a slash command to isolate the local server.
- **Lost history** can mean a different account, expired guest cookie, missing disk or incorrect DB_PATH. Check those before changing the service.

## Backups and operations

Use SQLite’s online backup API against the live database. Run the following in a shell with access to the disk, changing the paths and filename for your environment.

```bash
python -c "import sqlite3; a=sqlite3.connect('file:/data/orbit.sqlite3?mode=ro',uri=True); b=sqlite3.connect('/data/backup-01.sqlite3'); a.backup(b); print(b.execute('PRAGMA integrity_check').fetchone()); b.close(); a.close()"
```

Copy backups to protected storage outside the service disk. Test restoring to a separate path first. Stop writes before switching databases. Keep the previous database and matching sidecars together until the replacement passes integrity and application checks. Backups contain private data and session records.

Monitor response failures, rate-limit events and disk usage. Orbit application logs include timings and tool counts without prompts or keys. The HTTP health check verifies database access. It does not contact Google. For more than one process or host, move rate limits, cache invalidation and write coordination into shared infrastructure first.
