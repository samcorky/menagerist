# Deploying Menagerist

Running Menagerist for real: updating, rolling back, image tags, reverse proxies, database sizing and local overrides. For a first run, start with the quickstart in the [README](../README.md).

## Updating and image tags

```sh
docker compose pull
docker compose up -d
```

The `menagerist` container applies database migrations when it starts. Before it upgrades an existing database it writes a verified backup archive to `./backups` (turn this off with `MENAGERIST_BACKUP_BEFORE_MIGRATE=false`), so a failed upgrade can be restored.

`compose.yaml` follows the `latest` image unless `MENAGERIST_IMAGE` says otherwise ([Compose variables](settings.md#compose)). Set it in a `.env` file next to `compose.yaml` to choose another tag:

| Tag                 | What it is                                                                                                                                                                                                               |
| ------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `latest`            | The most recent release. The `0.` in the version only means the project is not yet stable, so those releases count; release candidates (`0.2026.11.0rc1`) do not.                                                        |
| `0.2026.11.0`       | One release, by version, which never moves, even when a hotfix (`0.2026.11.0.post1`) follows it. Pin this to update only when you choose to.                                                                             |
| `0.2026.11.0.post1` | A hotfix for that release, made for a fix to the release process or packaging rather than for new features. It gets its own exact tag and moves `latest`, `0.2026.11` and `0.2026`; `0.2026.11.0` stays as it was built. |
| `0.2026.11`         | The newest release of that month, including a `.post` hotfix. Follow this to take patches and hotfixes but not the next month's changes.                                                                                 |
| `0.2026`            | The newest release of that year.                                                                                                                                                                                         |
| `0.2026.11.0rc1`    | A release candidate, published ahead of its release for testing.                                                                                                                                                         |
| `edge`              | The latest commit on `main`.                                                                                                                                                                                             |
| `sha-<commit>`      | One exact commit, by its first seven characters. Not every commit on `main` gets one: a newer merge cancels an older build that is still running.                                                                        |

A tag moves only when the release is the newest it covers. A hotfix for an older month (a `.post` of `0.2026.10.0` once `0.2026.11.0` is out) moves its own month tag, `0.2026.10`, but not `0.2026` or `latest`, which stay with the newer release. Pre-releases move none of the shared tags. Moving `latest` or a month tag back to an older release is not supported: pin the exact version instead.

### Checking where an image came from

Release images carry a signed build provenance attestation, made by the `Publish` workflow of this repository and stored beside the image in GHCR. Check it with the GitHub CLI:

```sh
gh attestation verify oci://ghcr.io/samcorky/menagerist:0.2026.11.0 --owner samcorky
```

It succeeds only when the attestation matches the image and was signed by this repository's workflow, so a rebuilt or altered image fails. Use the tag you pulled.

## Rolling back to an earlier release

Every release image stays in GHCR under its version tag and its `sha-<commit>` tag, so a known-good one can be pinned again. Put it in the `.env` file next to `compose.yaml`:

```sh
MENAGERIST_IMAGE=ghcr.io/samcorky/menagerist:0.2026.10.2
```

then run `docker compose up -d`. If the release you are leaving applied no database migration, that is the whole rollback.

Migrations only run forward. If the newer release did migrate the database, the earlier image cannot use it, and the way back is the `pre-migration` backup that was written just before the upgrade (see [Updating](#updating-and-image-tags)). A restore only works onto a database at the revision the archive was taken at, so start the older image on an empty database first:

1. Optionally keep what you have: `docker compose run --rm --no-deps menagerist backup create` writes an archive of the current data to `./backups`. Anything entered since the upgrade is otherwise lost.
2. Stop the stack with `docker compose down`, then delete the database volume: find it with `docker volume ls` (it is called `<project>_postgres-data`) and remove it with `docker volume rm`. This erases the database; the archives in `./backups` are untouched.
3. Pin the older tag as above and start only the app and database: `docker compose up -d postgres menagerist`. The empty database is set up at that release's own revision, and no backup is taken because there is nothing to protect.
4. Find the archive labelled `pre-migration` with `docker compose run --rm --no-deps menagerist backup list`. Its `ALEMBIC_REVISION` is the revision before the upgrade.
5. Stop the app with `docker compose stop menagerist`, then restore: `docker compose run --rm --no-deps menagerist backup restore <id>`. It refuses if the revisions differ (even with `--replace`) or if the database is not empty, which is why step 3 must not have run the newer image first.
6. Start everything: `docker compose up -d`.

This procedure, including the pre-migration `backup create` step, is checked automatically in CI against a real schema change (the per-user favourites migration): a backup taken at the old revision is refused on the new one, even with `--replace`, and restores cleanly onto a database still at the old revision.

The archive holds the original media files and everyone's account pictures, so they come back even onto a new media volume. It does not hold thumbnails, which are made again from the originals: if you also lost the media volume, run `docker compose run --rm --no-deps menagerist media regenerate-thumbnails --yes` after the restore, or the thumbnails stay blank until you do.

To move forward again, set `MENAGERIST_IMAGE` back to the newer tag (or delete the line to follow `latest`) and run `docker compose pull` then `docker compose up -d`. The upgrade writes a fresh pre-migration backup first. The backup commands are described in [backend/README.md](../backend/README.md).

## Behind a reverse proxy

Menagerist leaves TLS to a reverse proxy. [REVERSE-PROXY.md](REVERSE-PROXY.md) lists what the proxy must do, the settings to change, and an nginx, a Caddy and a Traefik example. Without `MENAGERIST_API_TRUSTED_PROXIES`, every visitor shares the proxy's address and sign-in can lock for everyone.

## Deployment notes

No other website may call the API unless you list its origin in `MENAGERIST_API_CORS_ORIGINS` (only needed if the frontend is hosted separately). Menagerist does not send `Strict-Transport-Security`; set it at the TLS-terminating proxy (see [REVERSE-PROXY.md](REVERSE-PROXY.md#send-hsts-from-the-proxy)). The public `/api/health/ready` answers only pass or fail; measurements are for administrators at `/api/v1/system/health/ready/detail`.

A large import or export can run from the server's shell instead of the browser: `docker compose exec menagerist menagerist content import /data/signed.csv --username sam --item-type signature --follow`, or `content export`. The file must be inside the container, such as under a mounted folder. See [CONTRIBUTING.md](../CONTRIBUTING.md#first-run-and-accounts) for every option.

## Looking for updates

The update check contacts two hosts: `github.com` (the repository's releases) and, on a development build such as the `edge` image, `ghcr.io`, to read which commit the published `edge` image was built from and tell you whether yours is the current one. Both are read anonymously, with no token, and are sent only what any request sends: your address and a `Menagerist/<version>` user agent. Nothing about your collection leaves the instance.

It runs on `MENAGERIST_RELEASE_CHECK_SCHEDULE` (default `20 5 * * *`), once in the background each time the app starts (unless a check was made recently; set `MENAGERIST_RELEASE_CHECK_ON_STARTUP=false` to skip it), and whenever an administrator chooses Check now on the Status page. Set the schedule empty to stop the timer while leaving Check now available.

To stop the instance calling out at all, set `MENAGERIST_RELEASE_CHECK_ENABLED=false`. The scheduled job is then not registered (so it is not on Administration > Scheduled tasks and cannot be run by hand), Check now is unavailable, and the Status page says checks are turned off by the deployment. It is a deployment setting on purpose, so an administrator cannot turn it back on from the interface; changing it needs a restart of both the app and the worker.

## Enrichment sources

An item can be filled in from an outside source, such as a book from its ISBN. Every source is **off** until an administrator turns it on, and nothing contacts one while it is off. Turn a source on from the Admin settings page, in its own section (for example Open Library), or with `menagerist settings set enrichment_open_library.enabled true` from the server's shell, or set its variable, which locks the setting in the app. A source that needs a key reads it from its own variable or a secret file, never the app, so keys never reach the database, a backup or the API.

**Open Library** (books, and their authors) needs no key: `MENAGERIST_ENRICHMENT_OPEN_LIBRARY_ENABLED=true`. When it is used, the ISBN, or the title or author a person typed, is sent to `openlibrary.org` with the usual `Menagerist/<version>` user agent. Open Library asks applications to identify themselves with a contact address and gives identified requests three a second instead of one, so set `MENAGERIST_HTTP_CONTACT` to an email or web address (it is added to the user agent of every outbound request). It also asks that its API is used for people looking things up, not in bulk, with responses cached where possible; [register your use of it](https://openlibrary.org/developers/api) if you use it often. Its data carries no new copyright claim from Open Library, but cover images can carry their publishers' rights. See [settings.md](settings.md) for every variable.

**MusicBrainz** (albums, their releases and artists) needs no key: `MENAGERIST_ENRICHMENT_MUSICBRAINZ_ENABLED=true`. When it is used, the title, artist, barcode or MusicBrainz id a person typed is sent to `musicbrainz.org`. MusicBrainz allows an application one request a second and asks it to identify itself, so set `MENAGERIST_HTTP_CONTACT` before turning it on; each lookup here is one request and the rate cannot be raised. Its data is CC0. Cover art is shown from the Cover Art Archive but never saved, as it carries its owners' rights.

**Wikidata** (films, TV series, books and people) needs no key: `MENAGERIST_ENRICHMENT_WIKIDATA_ENABLED=true`. When it is used, the title, name, or IMDb, TMDB, Open Library or Wikidata id a person typed is sent to `www.wikidata.org`. Its data is CC0. Its user-agent policy asks for a contact, so set `MENAGERIST_HTTP_CONTACT`. No pictures are taken from it.

**VIAF** (people and organisations) needs no key: `MENAGERIST_ENRICHMENT_VIAF_ENABLED=true`. When it is used, the name, VIAF number, Wikidata id or ISNI a person typed is sent to `viaf.org`. Its data is ODC-By, which asks for the credit shown with it. No pictures are taken from it.

**Discogs** (records and CDs: releases, albums, artists and labels) needs your own personal access token. Create a free account at [discogs.com](https://www.discogs.com/), generate a token under Settings, Developers, and give it as `MENAGERIST_ENRICHMENT_DISCOGS_PERSONAL_ACCESS_TOKEN` (or a `menagerist_enrichment_discogs_personal_access_token` secrets file), then turn the source on with `MENAGERIST_ENRICHMENT_DISCOGS_ENABLED=true` or from the Admin settings page. What a person types, and their token, are sent to `api.discogs.com`. Its release data is CC0 and can be saved onto items; its pictures are restricted, so they are shown through this server and never saved. Its [API terms](https://support.discogs.com/hc/en-us/articles/360009334593-API-Terms-of-Use) forbid charging for what it gives free and allow nothing shown to be more than six hours old, so lookups are kept for six hours at most. This application uses Discogs' API but is not affiliated with, sponsored or endorsed by Discogs. "Discogs" is a trademark of Zink Media, LLC.

**IGDB** (video games) needs your own Twitch application. Register one at [dev.twitch.tv/console/apps](https://dev.twitch.tv/console/apps) (Twitch asks for two-factor sign-in first), then give its client ID as `MENAGERIST_ENRICHMENT_IGDB_CLIENT_ID` and its client secret as `MENAGERIST_ENRICHMENT_IGDB_CLIENT_SECRET` (or a `menagerist_enrichment_igdb_client_secret` secrets file), and turn the source on with `MENAGERIST_ENRICHMENT_IGDB_ENABLED=true` or from the Admin settings page. The server gets its own access token from `id.twitch.tv` with them, and sends what a person types to `api.igdb.com`. Twitch's [Developer Services Agreement](https://legal.twitch.com/legal/developer-agreement/) applies, and IGDB is free for non-commercial use under it. A game's cover, or a platform's or company's logo, can be saved as the item's own picture, from `images.igdb.com`.

**TVmaze** (television series and the people in them) needs no key. Turn it on with `MENAGERIST_ENRICHMENT_TVMAZE_ENABLED=true` or from the Admin settings page. What a person types is sent to `api.tvmaze.com`. Its data is licensed [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/): it is credited to TVmaze where it shows, and what you save from it and pass on keeps that licence. See its [API page](https://www.tvmaze.com/api).

**TMDB** (films, TV series, people and film collections) needs your own access token, and is for personal, non-commercial use only: TMDB's terms do not allow it in a service that is sold or run for profit, and whether a use is commercial is TMDB's decision. Create a free account at [themoviedb.org](https://www.themoviedb.org/), copy the **API Read Access Token** from its API settings, and give it as `MENAGERIST_ENRICHMENT_TMDB_READ_TOKEN` (or a `menagerist_enrichment_tmdb_read_token` secrets file), then turn the source on with `MENAGERIST_ENRICHMENT_TMDB_ENABLED=true` or from the Admin settings page. Without the token a search says so and contacts nothing. What a person types, and their token, are sent to `api.themoviedb.org`; posters and photos are fetched through this server when a result is shown and are never saved, since TMDB does not allow its information to be kept for long. Wherever its results show, the credit line TMDB asks for is shown: "This application uses TMDB and the TMDB APIs but is not endorsed, certified, or otherwise approved by TMDB."

Each source also has two settings of its own, on the same Admin settings page (or as `MENAGERIST_ENRICHMENT_<SOURCE>_CACHE_HOURS` and `MENAGERIST_ENRICHMENT_<SOURCE>_LOOKUPS_PER_SECOND`). **Keep lookups for** (default 24 hours, six for Discogs; `0` turns it off) is how long a search or a fetched record is remembered, so asking again does not contact the source. **Lookups a second** (default 1) is how fast this server asks the source, across all workers; a lookup can be up to three requests, so keep it at the source's published limit or below. A lookup that would go over the rate waits for the next second, and if the source is still being asked too fast the person is told to try again shortly. Remembered lookups are kept in the database in an unlogged table that is not backed up and is emptied by a crash.

## Database memory tuning

The Postgres container is capped at 512 MB and its memory settings are sized to match, which suits a small install. Raise the memory values together on a larger machine by setting them in a `.env` file next to `compose.yaml` (Compose reads it automatically) and recreating the stack. The variables (`POSTGRES_MEM_LIMIT`, `POSTGRES_SHARED_BUFFERS`, `POSTGRES_EFFECTIVE_CACHE_SIZE`, `POSTGRES_WORK_MEM` and `POSTGRES_MAX_CONNECTIONS`), their defaults and when to change each are listed under [Compose variables](settings.md#compose).

For example, a machine with 2 GB to spare for the database: `POSTGRES_MEM_LIMIT=2g`, `POSTGRES_SHARED_BUFFERS=512MB`, `POSTGRES_EFFECTIVE_CACHE_SIZE=1GB`. To see the values in effect: `docker compose exec postgres psql -U menagerist -c "SHOW shared_buffers"`.

## Web server workers

`MENAGERIST_SERVER_WORKERS` is `auto` by default (or a number from `1` to `16`). `auto` follows the advice in [Granian's documentation](https://github.com/emmett-framework/granian), which Menagerist runs on: one worker per CPU core on a plain host, and one worker per container on Docker and Kubernetes, scaling by running more containers. So the Docker image runs one worker, and so does `serve --reload` for development. One worker already serves many requests at once, because it is asynchronous. Set a number to override it, for example on a many-core machine where you would rather not run several containers. Each worker can hold up to `MENAGERIST_DATABASE_POOL_SIZE` plus `MENAGERIST_DATABASE_MAX_OVERFLOW` database connections (5 and 10 by default, so 15), and the background worker the same again, so at startup the server reads Postgres' `max_connections` and logs a warning if the pools could exceed it; raise `POSTGRES_MAX_CONNECTIONS` with the workers, or lower the pool settings. A changed setting can take up to 5 seconds to reach every worker.

## Prometheus metrics

Menagerist can be scraped by [Prometheus](https://prometheus.io/). It is off by default: set `MENAGERIST_API_METRICS_ENABLED=true` (in `.env` with the Compose file) and recreate the stack. Until then `GET /api/v1/system/metrics` answers 404.

Prometheus cannot sign in, so it reads the metrics with a personal access token. An administrator makes one on their **Account** page: **New token** under **Personal access tokens**, then **Metrics only**. Such a token cannot read the collection, and the list shows it as "Read metrics". Only an administrator can give it, and a token made by anyone else cannot read the metrics. From the server's shell instead, `menagerist identity token create --username <admin> --name prometheus --grant system:metrics:read --output-file <file>` asks for that administrator's password and writes the token to a file only its owner can read. Put the token in a file next to `prometheus.yml` and point the scrape at it:

```yaml
scrape_configs:
  - job_name: menagerist
    metrics_path: /api/v1/system/metrics
    scheme: https
    authorization:
      credentials_file: /etc/prometheus/menagerist-token
    static_configs:
      - targets: ["menagerist.example.com"]
```

Without Prometheus scraping the server, node_exporter's textfile collector can read the same metrics from a file: run `menagerist metrics --output-file /var/lib/node_exporter/textfile/menagerist.prom` from cron. The file is replaced in one step, so the collector never reads half of it. Use this instead of scraping, not as well, or every series is counted twice.

The metrics, all without a person, item or path in a label:

| Metric                                                      | Meaning                                                                                                                                                                                                                                                                                                                                                                                                                                                                             |
| ----------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `menagerist_info{version}`                                  | The installed version, always 1.                                                                                                                                                                                                                                                                                                                                                                                                                                                    |
| `menagerist_http_requests_total{method,route,status_class}` | API requests, by route pattern such as `/api/v1/items/{item_id}` and status class (`2xx`). A path that matched no route counts as `unmatched`. Health probes and the scrape itself are not counted.                                                                                                                                                                                                                                                                                 |
| `menagerist_http_request_duration_seconds{method,route}`    | A histogram of how long API requests took.                                                                                                                                                                                                                                                                                                                                                                                                                                          |
| `menagerist_outbound_requests_total{service,status_class}`  | Requests Menagerist made to other services, by service and outcome: a status class such as `2xx`, or `timeout`, or `error` for one that got no reply (refused address, network failure, too large). Redirects count as one request. Services: `tmdb`, `discogs`, `igdb`, `digikey`, `musicbrainz`, `open_library`, `tvmaze`, `viaf`, `wikidata`, `github_releases`, `ghcr`, `nominatim`, `photon`, `cataas`, `linked_file` (Save a copy) and `import_file` (files an import names). |
| `menagerist_outbound_request_duration_seconds{service}`     | A histogram of how long those requests took, redirects included.                                                                                                                                                                                                                                                                                                                                                                                                                    |
| `menagerist_job_runs{job,status}`                           | Kept scheduled-job runs. Old runs are pruned, so this is a gauge.                                                                                                                                                                                                                                                                                                                                                                                                                   |
| `menagerist_job_last_success_timestamp_seconds{job}`        | When each job last succeeded. Alert on `time() - ...` for a backup that has stopped.                                                                                                                                                                                                                                                                                                                                                                                                |
| `menagerist_worker_last_heartbeat_timestamp_seconds`        | When a scheduler worker last reported in. Missing until one has.                                                                                                                                                                                                                                                                                                                                                                                                                    |
| `menagerist_sign_in_locked{kind}`                           | Sign-in locks held now: `account`, `unknown_name` (guessing) and `address`.                                                                                                                                                                                                                                                                                                                                                                                                         |
| `menagerist_storage_free_bytes{area}`                       | Free space on the disk behind `media`, `backup` and the other storage areas.                                                                                                                                                                                                                                                                                                                                                                                                        |
| `menagerist_items`, `menagerist_users`                      | Items not in the bin, and people with an account.                                                                                                                                                                                                                                                                                                                                                                                                                                   |
| `menagerist_media_bytes`, `menagerist_database_bytes`       | Size of the stored original files, and of the database.                                                                                                                                                                                                                                                                                                                                                                                                                             |

Counts are added up across every process: each web worker and each scheduler worker, in however many containers, on however many machines. Each keeps its own counts in memory and saves them to the database once a minute and once more as it stops, so the scrape shows the total whichever container answers it, up to a minute behind. When a process stops, its counts are added into a running total for stopped processes rather than dropped, so the totals only go up and a restart does not look like a burst of traffic. A process that crashes loses at most its last minute. The totals start from zero only when the `process_metrics` table is emptied; backups leave it out. Nothing needs mounting or setting beyond `MENAGERIST_API_METRICS_ENABLED`.

## Host folders must be writable by the container (Linux)

The container runs as user `1000:1000`. The named volumes (`media-data`, `postgres-data`) are set up with the right owner by the image, but a folder on the host that Compose bind-mounts, such as `./backups` in `compose.yaml` or `./data/media` in the override below, is created by Docker as `root` if it does not exist yet on Linux. The app then cannot write to it, so backups fail with a permission error. Create the folders yourself before the first `docker compose up`:

```sh
mkdir -p backups data/media
```

If your user is not uid 1000, also run `sudo chown 1000:1000 backups data/media`. A folder Docker already created as root needs the same `chown`. Docker Desktop on Windows and macOS maps ownership itself, so none of this is needed there.

## Secrets from files

Any setting can be read from a file as well as from its environment variable, so a secret such as the database password or the first-admin password need not sit in `.env` or show up in `docker inspect`. Docker and Compose mount secrets in `/run/secrets`; a file there named after the variable (`MENAGERIST_DATABASE_PASSWORD`, or in lower case) supplies that setting, and its trailing newline is ignored. The environment variable wins when both are set, so a secret file never overrides a value in `.env`. A host with no `/run/secrets` directory is unaffected.

The [settings reference](settings.md) marks the settings worth keeping this way: any row whose notes say "Sensitive" holds a credential or a URL that can carry one, such as `MENAGERIST_DATABASE_PASSWORD` and `MENAGERIST_IDENTITY_INITIAL_PASSWORD`. Settings that are not marked work the same way, but there is little to gain.

The database connection is a set of separate settings (`MENAGERIST_DATABASE_HOST`, `_PORT`, `_USER`, `_PASSWORD` and `_NAME`), so only the password needs to be secret. Type it as it is: it is percent-encoded for you, so characters such as `@`, `/` and `:` need no escaping. `MENAGERIST_DATABASE_URL` still works as a single value, and when it is set it replaces all five parts; use it for query options such as `?ssl=require`, which have no setting of their own.

`compose.yaml` takes the password from `POSTGRES_PASSWORD` (default `menagerist`) and gives it to the database container and to the app and worker, so you set it once, in `.env`. To keep it out of `.env` and `docker inspect`, use a secret instead. A secret is mounted under its own name, so call it after the variable (lower case is fine). Postgres reads its copy through `POSTGRES_PASSWORD_FILE`. In `compose.override.yaml`:

```yaml
secrets:
  menagerist_database_password:
    file: ./secrets/database_password

services:
  postgres:
    environment:
      POSTGRES_PASSWORD: !reset null
      POSTGRES_PASSWORD_FILE: /run/secrets/menagerist_database_password
    secrets:
      - menagerist_database_password
  menagerist:
    environment:
      MENAGERIST_DATABASE_PASSWORD: !reset null
    secrets:
      - menagerist_database_password
  worker:
    environment:
      MENAGERIST_DATABASE_PASSWORD: !reset null
    secrets:
      - menagerist_database_password
```

Keep `./secrets` out of version control and readable only by you. A setting read from a file counts as set by the deployment, the same as one from the environment.

## Your own changes: `compose.override.yaml`

Compose merges a file named `compose.override.yaml` onto `compose.yaml` automatically, so local choices stay out of the shipped file and survive an update. The repository ignores it (`.gitignore`), so create it yourself next to `compose.yaml`. Compose merges the two rather than replacing the service: a single value you set (an image, a command) replaces the one in `compose.yaml`, mappings such as `environment` are combined, and lists of `ports`, `volumes`, `labels` and `networks` are added to, with an entry replacing the one that has the same container path or published port. For example, keep media and backups in plain folders you can see and back up, and reach the database from the host for a one-off query:

```yaml
services:
  menagerist:
    volumes:
      - ./data/media:/data/media
      - ./backups:/data/backups
  worker:
    volumes:
      - ./data/media:/data/media
      - ./backups:/data/backups
  postgres:
    ports:
      - "127.0.0.1:5432:5432"
```

Create those folders first (see above). Give the app and the worker the same volumes, as above, because both read and write media. To drop an entry from `compose.yaml` rather than add to it, write the list with `!override` (replace the whole list, as `ports: !override []` does in [REVERSE-PROXY.md](REVERSE-PROXY.md)) or `!reset`. `docker compose config` prints the merged result to check it. Running `docker compose -f compose.yaml up` skips the override.

Compose also accepts `compose.override.yml`, and the repository's own development file (gitignored, used by `poe docker-up` and read by `poe generate-settings-docs`) is spelt that way. This documentation uses `.yaml` throughout, to match `compose.yaml`. Keep only one of the two: with both present Compose warns and uses the `.yml` one.
