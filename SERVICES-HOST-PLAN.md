# Plan: fsn1-services (formerly imagor-01) hosts the shared services

Status: **decided 2026-11-29** — start on this CAX41 at its current cost and upgrade only when traffic justifies it.
## Progress log

**2026-11-29**
- Hetzner server `imagor-01` (id 171586792) renamed `fsn1-services`; labels unchanged. OS hostname not changed yet.
- Docker 29.1.3 (Ubuntu packages) installed; `vm.max_map_count=1048576` in `/etc/sysctl.d/99-elasticsearch.conf`.
- **Elasticsearch moved.** `/opt/elasticsearch` (compose, certs, secrets copied server to server) runs
  **9.5.7** on fsn1-services: heap 4 GB, limit 8 GB, data `/srv/elasticsearch/data` (local NVMe, 30 GB).
  Cold copy of the 9.5.3 data directory: hot rsync (5 min 20 s), then stop, final sync, start — **50 s of
  search downtime** (09:30:42–09:31:32 local).
- **Old endpoint kept.** fsn1 runs `/opt/elasticsearch-proxy` (`survos-es-proxy`, haproxy TCP passthrough)
  with aliases `elasticsearch` and `survos-es` on `survos-es-private` and `pressia`, and `127.0.0.1:9200`.
  Apps keep `https://elasticsearch:9200`, the same CA and API keys; no app config changed. Verified: TLS
  verifies through both networks and localhost; production kpa sees its indexes (2,560 songs); no ES errors
  in mediary, harvest, packages or ff logs.
- The old `survos-es` container on fsn1 is **stopped, not removed**; its volume `fsn1-es-data` is intact.
  Rollback: `docker compose stop` in `/opt/elasticsearch-proxy`, then `docker compose start elasticsearch`
  in `/opt/elasticsearch` on fsn1 (writes made after the switch would be lost).
- Instead of a private network (step 1), the Hetzner firewall opens 9200 and 5432 to fsn1-survos's IPv4
  (46.225.149.37) only. ICMP is blocked; TCP connects from fsn1 in well under 10 ms.
- **Postgres 19.0** running as `survos_pg19` (`/opt/postgres19`, data `/srv/postgres19`), built from the dev
  image on arm64: pg_textsearch 1.6.0, pgvector 0.8.7, PostGIS 3.7.0, shared_buffers 4 GB, scram-sha-256.
  Superuser password only in `/opt/postgres19/.env` (600). No app databases yet; pgBackRest not set up yet.
- Tailscale 1.104.7: `fsn1-services` is in the **tacman@gmail.com** tailnet as `fsn1-services.taile4ee61.ts.net`
  (100.124.73.0), with the Mac and `fsn1`. The Hetzner firewall opens UDP 41641 for direct connections. Postgres
  and ES are reachable over the tailnet; on the public IP only from fsn1.
- **kpa is the first app on Postgres 19.** `kidpanalley` was created from the baseline migration
  (`Version20261129114129`, built in a scratch database and restored), then the data was copied from 18 with kpa
  stopped (row counts match, sequences set, 2,559 song vectors). Dokku `DATABASE_URL` now points at
  `178.105.254.210:5432`; the old value is kept as `DATABASE_URL_PG18` for rollback. kpa `main` (866ced0) was
  deployed; its predeploy migrate reported "Already at the latest version". Production 18's `kidpanalley` is
  untouched.
  - **Lesson:** `dokku ps:start` re-runs the app.json predeploy task. The *deployed* kpa still had the five old
    migrations, so starting it against the baseline-built database failed ("relation audio already exists") and
    kpa was down for about 6 minutes (09:42–09:48) until the new code was deployed. For later apps whose
    migrations do not change, copying the whole database (schema + `doctrine_migration_versions`) avoids this;
    for a baseline swap, deploy the new code in the same step.
- **Postgres 19 backups.** pgBackRest 2.60.1 is in the image (with `ca-certificates`, needed for Object Storage
  TLS). `/opt/postgres19/pgbackrest.conf` (600, uid 999) is mounted at `/etc/pgbackrest/pgbackrest.conf`: repo1 =
  bucket `survos-pgbackrest`, path `/pgbackrest19`, **aes-256-cbc encrypted with the same passphrase as the 18
  repository**, retention 4 fulls, stanza `survos19`. WAL archiving is on (`archive_timeout=300`).
  - Cron on fsn1-services: `/root/pgbackrest19-backup.sh full` Sundays 01:30 UTC, `diff` Mon–Sat 01:30; log
    `/var/log/pgbackrest19.log`.
  - First full backup `20261129-145321F`: 58.9 MB, 19.4 MB in the repository.
  - **Restore tested:** `/root/pg19-restore-test.sh` restores into a scratch container, replays WAL, and
    compares kidpanalley's row counts with the live server — all tables match; it cleans up after itself.
  - A restore must start Postgres with production's settings (at least `max_connections=200`), which live on the
    compose command line, not in `postgresql.conf`; recovery aborts otherwise.
  - Keep the cipher passphrase somewhere outside both servers (password manager). The 18 config says its other
    copy is on dokku-ash, which may no longer exist.
- **App databases moved to 19** (2026-11-29) with `/root/pg19-move-app.sh <app>` on fsn1, run as
  `ssh -A -o ControlPath=none fsn1-root ...`. It stops the app, dumps from 18, restores on 19, compares row
  counts per table, keeps the old URL as `DATABASE_URL_PG18`, then starts the app; any failure rolls back.
  All row counts matched and every site answered the same before and after.
  - vt 86 s · ff 103 s · ink 118 s · mastheads 96 s · pgsc 76 s · searchbench 80 s · ssai 228 s
  - packages (bundles2) 163 s · zm 142 s · bill 161 s · pressia 130 s · rsun 255 s · harvest (musdig) ~70 s
  - claims (2026-11-30, 5.6 GB, idle since 2026-11-17): copied live with `/root/pg19-copy-claims.sh`
    (150 s, row counts match), then `/root/pg19-switch-claims.sh <app>` repointed `CLAIMS_DATABASE_URL`
    in harvest, zm and mediary and zm's `MEDIARY_RO_DATABASE_URL`; old values kept as `<KEY>_PG18`.
    Run it detached (`setsid nohup`): a foreground ssh hung after harvest's restart. Most rows are
    free-to-regenerate `@import` claims; the store itself is being rethought separately.
  - Per-app `dokku postgres` services (2026-12-03) with `/root/pg19-move-svc.sh <app> [service]`: stop,
    dump/restore/compare per linked service, `dokku --no-restart postgres:unlink`, set the same keys to 19
    (old values as `<KEY>_PG18`), start. Keys are matched by `host:port/db`, so a `postgresql://` URL counts.
    `NO_START=1` stops after the config switch (for an app that needs a fresh deploy anyway).
    - bard · bookworm · cue (cue_db + cue_ost_db) · ddys · foundation · no-agenda · priceit · rph · rutado
      · showcase · memorialatlas (stonestory_db) · tree-demo — all row counts matched.
    - Gotchas hit on the way:
      - `ps:start` on a stopped app re-runs the release (predeploy + image commit), so it exposes problems
        unrelated to the database. foundation failed once on a containerd "lease does not exist" error while
        another build ran; run moves one at a time with nothing else building.
      - no-agenda had a storage mount at `/app/var/ai-batch` (added 2026-10-04, after its last deploy). The
        empty mountpoint is created root-owned and committed into the image, and herokuish's release `chown`
        then fails ("Operation not permitted"). Removed that mount; the data is still at
        `/app/var/storage/ai-batch` through the main storage mount. To mount it again, ship `var/ai-batch/`
        in the repo first.
      - `postgres:link` refuses while any config value contains the service URL, `*_PG18` included, so a
        rollback must unset those keys before re-linking. bookworm and no-agenda were left unlinked once by
        that.
      - bookworm was already down before the move: its image had been pruned. It was redeployed on
        heroku-php with `ext-pdo_duckdb` from survos/heroku-php-extensions (PHP 8.5.13).
    - The old services still run (about 350 MB together) and still hold the data: stop them after a quiet
      period, destroy later. ink-db was already unlinked (left over from ink's move).
  - mediary (9.0 GB) and lingua (2.3 GB) are on 19 too (moved by another session; checked 2026-12-03).
    lingua's unused `messenger` DBAL connection (`MESSENGER_DATABASE_URL`) still names the retired
    pg18 host 178.156.199.185, which no longer answers; no transport uses it.
  - Still on 18: fotostory (pg.survos.com). mattermost stays on its own PG16 service (third-party; PG19 is
    not on its supported list).

**Goal.** Split production into two machines in fsn1:

| host | runs |
|---|---|
| `fsn1-survos` (CCX33, €138.49/mo) | the Dokku apps and harvesting workers |
| `fsn1-services`, was `imagor-01` (CAX41, €40.99/mo + `imagor-lb` €6.99/mo) | **Postgres 19, Elasticsearch, imagor, rusto OCR** — the services the apps call |

No new server is bought. fsn1-services gives up scaling to zero: it is always-on. The rest of this document still says imagor-01 in places; it is the same machine.

## Why imagor-01

Measured 2026-11-29 (Hetzner metrics, 7 days, and on the hosts):

| | imagor-01 | fsn1-survos |
|---|---|---|
| CPU | 0.3–3% of one core, peak 4.7% (16 ARM cores, shared) | typically 1–2 of 8 cores, harvest bursts to 6.7; waits for CPU ~20% of the time |
| memory | 0.8 of 30 GB used | 19 of 30 GB used |
| disk | 3.4 of 301 GB used (local NVMe) | root 117 of 150 GB; ES on a 49 GB network volume (65% full) |
| runs | one podman container (imagor, :8000) behind `imagor-lb` | 140 containers |

CAX41s are currently sold out in fsn1, so this machine could not be bought again today.

What moves, as it runs now on fsn1:

| service | today | data | memory |
|---|---|---|---|
| Postgres 18.4 (`survos_pg`, timescaledb-ha) | standalone compose, `host.docker.internal:5432` | 29 GB, 54 databases | 2.4 GB, shared_buffers 1.9 GB |
| Elasticsearch 9.5.3 (`survos-es`) | compose, Docker alias `elasticsearch:9200`, API key + CA | 30 GB on volume `fsn1-es-data` | 3.9 of 6 GB limit, 2 GB heap |
| imagor | Dokku app `imagor` (`imagor.survos.com`, via Cloudflare) **and** a podman copy on imagor-01 | — | 150 MB |
| rusto OCR | Dokku app `ocr-api` (`mistral-rusto.survos.com`) | models baked in | 768 MB limit; runs out of memory on large images |

The ~15 per-app `dokku.postgres.*` containers are folded into the shared cluster as part of this (one shared Postgres is the architecture).

## Resource budget on imagor-01 (32 GB, 16 cores, 285 GB free)

| service | memory | disk |
|---|---|---|
| Elasticsearch | heap 4 GB, container limit 8 GB | 30 GB, room to grow |
| Postgres 19 | shared_buffers 4 GB, effective_cache_size 12 GB | 30 GB (smaller after the dump/reload) |
| rusto | 3 GB limit, pool size 2 (ends the 768 MB out-of-memory restarts) | models in the image |
| imagor | 2 GB | none (S3) |
| OS page cache | the rest, ~12 GB | |

Backups stay off-host: pgBackRest and ES snapshots go to Hetzner Object Storage.

## Steps

### 0. Decide (before anything is created)
- **Retire the fleet experiment (decided).** The podman imagor on this machine, `imagor-lb` (€6.99/mo) and the
  `purpose=imagor` label were for dispatching a fleet of imagor workers. The canonical imagor is the Dokku app
  `imagor` on fsn1 (`imagor.survos.com`). Stop and remove the podman container, then delete `imagor-lb` and the
  firewall rule "imagor from imagor-lb only". Before deleting the load balancer, confirm nothing (DNS, Cloudflare,
  an app's `IMAGOR_HOST`) still points at its IP 91.98.219.118.
- **Container runtime.** With the podman experiment gone, install Docker Engine: one runtime on both hosts,
  matching `~/sites/postgres/compose.prod.yaml` (`docker compose`).

### 1. Private network
- Create a network in `eu-central` (e.g. `fsn1-private`, 10.0.0.0/24) and attach both servers. Free.
- Measure round-trip from fsn1 to imagor-01 over it. Expect well under 1 ms; stop if it is not.
- Bind Postgres, ES, rusto and imagor to the private IP only. Hetzner Cloud firewalls do not filter private-network traffic, so restrict on the host (ufw/nftables): 5432, 9200, 8895 and imagor's port from 10.0.0.0/24 only. The public firewall keeps only SSH.
- Delete the three unused networks (`network-1`, `network-2`, `postgres-cluster-network-us-east`) while there.

### 2. Postgres 19 on imagor-01
- Build `~/sites/docker/postgres19/Dockerfile` (postgres:19 + pg_textsearch, pgvector, PostGIS from PGDG) for linux/arm64 — the local Mac image is already arm64. Move it into `~/sites/postgres` as the production image, replacing the timescaledb-ha pin.
- Add `pgbackrest` (PGDG package); new stanza (e.g. `survos19`) in the existing `survos-pgbackrest` bucket; weekly full + daily diff as today. **Restore once to a scratch path and compare row counts before moving any app.**
- Tune: shared_buffers 4 GB, effective_cache_size 12 GB, max_connections sized for the apps (113 open today), `scram-sha-256` only.

### 3. Elasticsearch on imagor-01
- **9.5.7** (arm64; production runs 9.5.3), single node, TLS with the existing CA. Upgrade to **9.6.0** when it
  ships: the `9.6` release branch exists (version 9.6.0, active 2026-11-29) but there is no release or image yet.
- Register an S3 snapshot repository on Hetzner Object Storage on both nodes; snapshot on fsn1, restore on imagor-01 (including the security feature state, so API keys survive), or rebuild indexes from their sources where that is simpler.
- `ELASTICSEARCH_DSN` changes from `elasticsearch:9200` to the private IP; `connect-app.sh` is updated to set it.

### 4. rusto and imagor
- Build `ocr-api` for linux/arm64 and run its own test stage (it tests against the pinned models). ONNX runtime on Linux arm64 is the one thing to confirm.
- Run it with 3 GB and pool size 2. Apps on fsn1 call it over the private network; `mistral-rusto.survos.com` keeps working through Dokku's proxy on fsn1 (forwarding to the private IP) or moves to its own TLS front on fsn1-services. Keep its allowlist.
- Deploy imagor fresh on fsn1-services (same image and config as the Dokku app), switch `imagor.survos.com`'s origin, and retire the Dokku `imagor` and `ocr-api` apps once the new ones have served for a while.

### 5. Move the apps' databases, one at a time
For each app: dump from 18, restore into 19 (what `bin/pg19-copy` does locally), set `DATABASE_URL` to the private IP with `serverVersion=19`, restart, check. A short write pause per app; nothing else moves.

Order:
1. Small, low-risk: wb (`packages`), pressia, rsun, bills, ff, the demos; the `dokku.postgres.*` apps.
2. **kpa**: start its production database fresh from the baseline migration (`Version20261129114129`), then load the data — no hand-marking of migrations needed.
3. lingua (2 GB), claims (5.6 GB), musdig (2.9 GB).
4. **mediary** (9.8 GB) last, after its refactor and a verified backup.

### 6. Retire
When nothing points at them: stop `survos_pg` and `survos-es` on fsn1 (keep the data for a while), then delete volume `fsn1-es-data` (49 GB, €2.80/mo) and the Dokku `imagor` / `ocr-api` apps.

## Rollback
Until step 6 everything old keeps running. An app goes back by restoring its previous `DATABASE_URL` / `ELASTICSEARCH_DSN`; a database moved after its switch would need a dump back to 18.

## Cost
Server: +€0. Private network: free. Savings: €6.99/mo (`imagor-lb`, with the fleet experiment) and later €2.80/mo (ES volume). The trade is that imagor-01 cannot scale to zero, and imagor/rusto bursts share cores with the databases — acceptable at today's load (both are a few percent of one core).

## Risks
- One machine holds data, search and images. Today one machine holds everything, so this is no worse.
- Shared ARM vCPUs: fine for current load; revisit with measurements if search latency suffers.
- ARM builds: Postgres, the extensions and ES are published for arm64; rusto needs its build verified.
