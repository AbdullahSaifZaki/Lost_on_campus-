# Private Ubuntu deployment

Run the server commands as root in `/opt/lost-on-campus`. Keep this directory root-owned with mode 0700. The production stack uses Docker Compose v2, Buildx, Python 3 on the host for configuration, OpenSSL and Restic. The app itself runs Python 3.14.11 in Docker. The API and worker connect to PostgreSQL through a shared local socket with password authentication. PostgreSQL has no network interface outside its container.

## Connect from a Mac or Linux computer

With SSH access to the server, keep this command running in a terminal. Substitute your SSH username and server address.

```sh
ssh -o ExitOnForwardFailure=yes -NT -L 127.0.0.1:8080:127.0.0.1:8080 username@server
```

Visit [the app](http://127.0.0.1:8080/) or [API documentation](http://127.0.0.1:8080/api/docs). If a tunnel already uses this port, reuse it. The host only publishes the web container on loopback. No router or firewall port changes are needed.

## Operate the installed stack

```sh
sudo -i
cd /opt/lost-on-campus
./deployment/campus ps
./deployment/campus logs --tail=30 api worker
systemctl list-timers campus-backup.timer
```

To update, back up first with `systemctl start campus-backup.service`. Copy the trusted application sources listed below, preserving the server's private configuration. Apply any new SQL migrations in order according to the API guide before starting the new version. Run `./deployment/campus deploy` to rebuild and wait for healthy containers. This may briefly interrupt service. Do not run `down -v` or replace the database secrets. Use `config -q` to validate Compose without displaying credentials.

## Enable login later

1. In Auth0, create a Single Page Application and an RS256 API. For the SSH address, set both Allowed Callback URLs and Allowed Logout URLs to `http://127.0.0.1:8080/`. Set Allowed Web Origins to `http://127.0.0.1:8080`.
2. Edit `/opt/lost-on-campus/.env.production` as root. Keep it mode 0600. The helper sources this trusted shell file. Use quoted values for special characters.
3. Set `AUTH0_ISSUER` to the tenant's HTTPS origin with a trailing slash, `AUTH0_AUDIENCE` to the API identifier, and `AUTH0_CLIENT_ID` to the SPA's public client ID. No client secret is needed. Run `./deployment/campus deploy`. This generates the public configuration and mounts it at `/js/config.js`.
4. Register each verified Auth0 subject once. Replace the example IDs with the actual Auth0 user IDs. Grant officer access only to authorized staff.

```sh
./deployment/campus account 'auth0|student-example' CAMPUS_USER
./deployment/campus account 'auth0|officer-example' SECURITY_OFFICER
```

For matching, assign a lost report to the appropriate officer as described in the [API guide](../docs/api.md#accounts-and-assignments). Open the administrator console with

```sh
./deployment/campus exec db sh -c 'PGPASSWORD="$POSTGRES_PASSWORD" exec psql -U postgres -d campus'
```

The worker polls for approved reports when `OPENAI_API_KEY` is configured. Extraction also needs `EXTRACTOR_MODEL`. It receives locally filtered descriptions and only officer-cleared photos. Use synthetic data for testing. Provider usage can incur costs. The API saves sanitized JPEGs directly under `/opt/lost-on-campus/media/photos`. Only the API mounts this private directory, owned by UID 10001. The encrypted backup includes it. No Blob token is required. Existing Blob installations must copy their original keys and verify the files before changing providers. Deleting a report hides its photo and retains audit history. Monitor disk usage for retained and abandoned files.

## Shared dashboard demo

The separate `campus-demo` Compose project requires Compose 2.24.4 or newer. Run its commands from the same deployment directory as root. It uses its own database, socket, generated passwords and `demo-media/` photo directory. The demo API and worker mount the demo code. The production containers do not include it. Demo accounts are shared. All visitors can switch between roles, read reports and photos, and change records. Use sample data only. Local keyword suggestions and word overlap simulate matching with no external AI requests. The demo limits photo storage to 128 MiB per role and limits writes across the workspace.

```sh
./deployment/campus demo init  # first installation only
./deployment/campus demo deploy
./deployment/campus demo ps
```

The first installation creates six sample reports. Clearing the demo leaves both dashboards empty across restarts and subsequent deployments. The demo database, demo secrets and uploaded demo photos are excluded from the production backup. For private viewing, forward port 8081 over SSH and open [the demo](http://127.0.0.1:8081/). Use the two buttons above the navigation to switch dashboards. The officer dashboard also opens directly at [the officer view](http://127.0.0.1:8081/?view=officer).

To publish **only the shared demo** temporarily, run

```sh
./deployment/campus demo --profile quick up -d tunnel
./deployment/campus demo url
```

The URL command checks the public demo configuration and both roles. Retry it after DNS updates if the address is still being set up. Run `python tests/demo_smoke.py https://your-address.trycloudflare.com/` from a development checkout with Playwright to test both screen sizes. The temporary address changes when the connector restarts. Stop public access after the presentation with

```sh
./deployment/campus demo --profile quick stop tunnel
```

Stopping the connector leaves both local services running. Use `./deployment/campus demo --profile quick down` to stop the full demo while preserving its data.

## Optional remote access

Leave the tunnel profile off until the app is ready to publish. Set up a dedicated remotely managed Cloudflare Tunnel with a hostname routed to `http://web:8080`. Add the new HTTPS callback, logout and web origin in Auth0. Store the token alone in `/opt/lost-on-campus/tunnel.token`, owned by UID 65532 with mode 0400. Start it with `./deployment/campus --profile tunnel up -d tunnel`. Stop it with `./deployment/campus --profile tunnel stop tunnel`. Keep SSH, Cockpit, PostgreSQL and the API's internal port private.

## Fresh installation only

On Ubuntu 24.04 install `docker.io docker-compose-v2 docker-buildx restic openssl python3 ca-certificates` and enable Docker. Copy `backend/`, `frontend/`, `deployment/`, `.dockerignore`, `pg_hba.conf`, `requirements.txt` and both `compose.production.yaml` and `compose.demo.yaml` to the root-owned directory. The build context excludes secrets. Keep source files readable inside the images and mark the three shell scripts executable.

```sh
cd /opt/lost-on-campus
./deployment/campus init
# Configure optional integrations in .env.production.
./deployment/campus deploy
```

The helper creates unique database passwords and a signing key once. It installs migrations 001–009 on a fresh database and checks the two latest functions on subsequent deployments. Existing older databases require manual migration. The tunnel and matching worker are separate profiles.

## Backup and recovery

The nightly timer runs at 01:30 UTC with up to five minutes of jitter. It saves the PostgreSQL roles, database dump and production deployment files including credentials and local photos to a dedicated encrypted repository. Retention is seven daily, four weekly and six monthly snapshots. Keep an offline copy of the repository password and a separate off-host backup. Neither the running database volume nor the retention of the existing host backup is modified.

The following setup is for a **new** backup repository only. The secondary disk must be mounted at `/srv/storage`.

```sh
set -e
mountpoint -q /srv/storage
umask 077
export RESTIC_REPOSITORY=/srv/storage/lost-on-campus-restic
export RESTIC_PASSWORD_FILE=/root/.config/lost-on-campus/restic.key
install -d -m 700 /root/.config/lost-on-campus
( set -C; openssl rand -hex 32 > "$RESTIC_PASSWORD_FILE" )
restic init
install -m 644 deployment/campus-backup.service deployment/campus-backup.timer /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now campus-backup.timer
```

Verify an existing installation with

```sh
systemctl start campus-backup.service
journalctl -u campus-backup.service -n 20
./deployment/check-restore
```

The check restores the latest snapshot to a private temporary directory and loads it into an isolated disposable PostgreSQL instance. It removes the test files and instance on exit. Plan for sufficient free disk space for the restored data.

For disaster recovery use the two Restic environment variables above and `restic restore latest --tag campus --target /root/campus-recovery --verify`. The recovered application is under `opt/lost-on-campus`. The database files are under `var/lib/lost-on-campus/backup`. Restore into an empty PostgreSQL 18 cluster with pgvector using a temporary superuser named `restore_admin`. Load `roles.sql` first, then restore `campus.dump` using `pg_restore -e -C -d postgres`. Follow the exact restore sequence in `check-restore`. Verify the restored instance before switching traffic.
