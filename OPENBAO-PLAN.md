# OpenBao: one home for our secrets

Status: **plan**, nothing installed. Written 2026-12-04.

## Why

An audit of the `.env.local` files in 49 apps (`~/sites/*`, `~/tacman/*`) found
678 settings under 408 names. Values were compared by hash; none were printed.

- **Repetition.** The same key is copied into many apps: OpenAI 14, `APP_SECRET` 13,
  S3 10, Mistral 9, imgproxy 9, Gemini/Anthropic/Meili/Typesafe/imagor 6 each.
- **Aliases.** The main S3 key pair has 8 names (`AWS_S3_ACCESS_ID`, `DUCK_S3_KEY`,
  `FF_PRINT_S3_KEY`, `HARVEST_S3_ACCESS_ID`, `PROD_S3_KEY`, `EMBEDDINGS_S3_ACCESS_KEY`,
  `INK_DFOLIO_S3_ACCESS_KEY`, `MEDIA_S3_KEY`). Also `MEDIARY_TOKEN`/`MEDIARY_API_TOKEN`,
  `GITHUB_TOKEN`/`GITHUB_SECRET`, `BREVO_SMTP_KEY`/`SMTP_PASSWORD`, the Mercure trio,
  `YOUTUBE_CLIENT_*`/`OAUTH_GOOGLE_CLIENT_*`.
- **Drift.** One copy disagrees with the rest: `OPENAI_API_KEY` (bench),
  `ANTHROPIC_API_KEY` (wb), `AWS_S3_ACCESS_ID` (harvest, media-depot),
  `HARVEST_READ_TOKEN` (fotostory). `MEDIARY_API_TOKEN` has three values.
- **Security.** bill and scorecard share an `APP_SECRET` locally, but scorecard is a
  stray second clone of bill (production bill has its own secret). Locally, six apps use one Meilisearch value for both the admin and search
  key. No real secrets are committed: an early match in harvest, media-depot and depot
  `.env` turned out to be `${…}` references and a dev placeholder.

Symfony 8.2's KeyManagement component (`#[Encrypted]`, experimental) does **not**
fix this: it encrypts database columns and has no env-var loader. It can use
OpenBao's Transit engine as its master-key service, which is phase 5 below.

## Design

**OpenBao is the single source of truth. Apps never call it at runtime.** A sync
command writes values where apps already read them: `dokku config:set` in
production, `.env.local` on the Mac. If OpenBao is sealed or down, every site keeps
running; we only lose the ability to change secrets until it's unsealed.

- **OpenBao, not HashiCorp Vault.** Same API, open source (MPL); Vault moved to the
  BSL. Symfony's `hashicorp-vault-key-management` bridge talks the Vault API, so it
  should work against OpenBao (verify in phase 5).
- **Placement: fsn1-services, next to Postgres 19 and Elasticsearch.** It's shared
  infrastructure, so it follows that host's pattern: a compose project in
  `/opt/openbao`, data under `/srv/openbao`, not touched by app deploys. Single node,
  integrated Raft storage, small footprint (low hundreds of MB of RAM). Checked
  2026-12-04: arm64 (OpenBao publishes arm64 images), 16 cores, ~19 GB RAM free, port
  8200 unused.
- **Tailnet only, not the internet.** Listen on the Tailscale IP (`100.124.73.0:8200`)
  and `127.0.0.1:8200`. The Hetzner firewall stays closed for 8200. The Mac reaches it
  directly at `https://fsn1-services.taile4ee61.ts.net:8200`, with a certificate from
  `tailscale cert` for that name. fsn1 is on the tailnet too, but Dokku apps don't
  need it (deploy-time sync).
- **Only the operator reads.** Phase 1-4 needs one human login (Tac) and no per-app
  credentials. AppRole per app comes only with phase 5 (runtime Transit).

### Secret layout (KV v2 at `kv/`)

One secret per credential, one canonical field name:

    kv/shared/openai          api_key
    kv/shared/anthropic       api_key
    kv/shared/mistral         api_key
    kv/shared/s3-museado      access_id, access_secret, endpoint, bucket
    kv/shared/imgproxy        key, salt
    kv/shared/meili           admin_key, search_key
    kv/shared/mercure         jwt_secret
    kv/apps/<app>/core        app_secret, oauth_google_client_id, ...

`shared/` holds anything two or more apps use; `apps/<app>/` holds the rest. Each
app gets its own `app_secret`.

### Per-repo manifest (committed, names only)

`config/secrets.yaml` maps each env var to a path and field. It's also how aliases die:
during migration an old name can point at the canonical secret.

```yaml
OPENAI_API_KEY: shared/openai#api_key
AWS_S3_ACCESS_ID: shared/s3-museado#access_id
AWS_S3_ACCESS_SECRET: shared/s3-museado#access_secret
APP_SECRET: apps/harvest/core#app_secret
```

### Canonical secrets (from the 2026-12-04 audit)

Env var names stay what each app's code reads; the manifest maps them to one stored
secret. So no app has to rename anything to stop the duplication.

| Stored secret | Env names that map to it today |
|---|---|
| `shared/s3-museado` | `AWS_S3_ACCESS_*`, `DUCK_S3_*`, `FF_PRINT_S3_*`, `HARVEST_S3_ACCESS_*`, `PROD_S3_*`, `EMBEDDINGS_S3_*`, `INK_DFOLIO_S3_*`, `MEDIA_S3_*` |
| `shared/s3-<other>` | `LOC_S3_*`, `LOC_JP2_S3_*`, `SEAWEED_S3_*` (one credential, one app) |
| `shared/mediary-api` | `MEDIARY_API_TOKEN`, `MEDIARY_TOKEN` (ssai reads the second) |
| `shared/harvest-read` | `HARVEST_READ_TOKEN` |
| `shared/mercure` | `MERCURE_JWT_SECRET`, `MERCURE_PUBLISHER_JWT_KEY`, `MERCURE_SUBSCRIBER_JWT_KEY` |
| `shared/meili` | `MEILI_ADMIN_KEY` → `admin_key`; `MEILI_API_KEY` → `search_key` |
| `shared/github` | `GITHUB_TOKEN`, `GITHUB_SECRET` |
| `shared/brevo` | `BREVO_SMTP_KEY`, `SMTP_PASSWORD`; `BREVO_API_KEY` separately |
| `shared/google-oauth` | `OAUTH_GOOGLE_CLIENT_*`, `YOUTUBE_CLIENT_*` (one OAuth client) |
| `shared/openai` | `OPENAI_API_KEY`, except searchbench, which has its own key on purpose (same in prod) |

Rename an env var in code only when two names in **one** app mean the same thing.

Production is the reference for values: on 2026-12-04 the stale copies were local
(`HARVEST_READ_TOKEN` in harvest, ink, mastheads, rut, zm; `MEDIARY_API_TOKEN` in mediary,
fotostory, ssai). Those were set to the production values. Production harvest also has a
real `MEILI_ADMIN_KEY` separate from its search key; locally both were the same value.

### Tooling

Two commands, shipped as one small Survos bundle so every app gets them by
`composer require`:

- `secrets:pull` reads the manifest, fetches from OpenBao, and rewrites a marked block
  in `.env.local` (`###> openbao ###` … `###< openbao ###`). Hand-written lines
  outside the block are left alone.
- `secrets:push <dokku-app>` sends the same values with
  `dokku config:set --no-restart`, then reports which apps need a restart.

Both print names and change status only, never values. A third command,
`secrets:who-uses <path>`, lists the apps whose manifests reference a secret. That
command is what makes rotation a single step.

## Phases

### 0. Clean up (no new infrastructure)

1. Pick canonical names; list the aliases above as "old → new".
2. Resolve the drifting values: find out which copy is live, then fix or delete the others.
3. Rotate the S3 key pair whose access ID was shown in a 2026-12-04 transcript (no
   committed secrets were found, so nothing else needs rotating for that reason).
4. ~~Shared `APP_SECRET`~~: `~/sites/scorecard` is a second full clone of bill (same
   origin, Dokku app and HEAD), so sharing is expected. Remove the stray clone instead.
5. Create a search-only Meilisearch key for apps that only search.

### 1. Stand up OpenBao on fsn1-services

1. Host headroom is checked (see Design). Before installing, add a `fsn1-services`
   entry to `~/.ssh/config`: today SSH works only by IP (`root@178.105.254.210`), and
   the tailnet name has no `known_hosts` entry. The OS hostname is still `imagor-01`.
2. `/opt/openbao/compose.yaml` with a pinned arm64 image tag (never `latest`), Raft
   data in `/srv/openbao`, listeners on the Tailscale IP and `127.0.0.1`, TLS from
   `tailscale cert`, file audit log on.
3. `bao operator init`. Decide the unseal scheme (below) and store the shares and the
   root token offline. Revoke the root token after creating Tac's admin login.
4. Enable `kv-v2` at `kv/`. Create the `admin` policy and Tac's login (userpass, or
   OIDC later).
5. Nightly `bao operator raft snapshot save` to object storage, the way pgBackRest
   already backs up Postgres 19 from this host (cron in root's crontab, log in
   `/var/log/`). Use its own bucket path, e.g. `survos-pgbackrest/openbao`. Write a
   restore-test script like `/root/pg19-restore-test.sh` and run it before relying on
   the backups. Snapshots are encrypted and useless without the unseal keys, so storing
   them off-host is safe. Keep the unseal shares in the same password manager as the
   pgBackRest passphrase, never on either server.

### 2. Load the secrets

A one-off import script reads every `.env.local`, groups values by hash, and proposes
a canonical path for each group (`shared/` when two or more apps hold the same value).
Tac confirms the mapping; the script writes to OpenBao and generates each repo's
draft `config/secrets.yaml`. It never prints a value.

### 3. Pilot, then roll out

Pilot on harvest: write the manifest, run `secrets:pull`, diff `debug:dotenv` before
and after, then `secrets:push harvest`. Then do the apps that share the most keys
(mediary, ssai, zm, mematlas, bench), then the rest. Retire alias names as each app
moves.

### 4. Rotation becomes routine

Rotate = update one path in OpenBao, `secrets:who-uses` to list apps, then
`secrets:pull` / `secrets:push` for each. First real use: the S3 rotation that the
fsn1 runbook's open question predicts if the museado buckets must be recreated.

### 5. Transit for encrypted columns (later)

Enable `transit/` with one key per app. Apps using Symfony KeyManagement or
`#[Encrypted]` get an AppRole limited to `transit/encrypt/<app>` and
`transit/decrypt/<app>`. braindump's two encryptor classes are the obvious pilot.

This phase **does** create a runtime dependency: decrypting needs OpenBao unsealed.
Use KeyManagement's stored data keys so only data-key unwraps hit OpenBao, and wait
for the component to leave experimental status before using it on anything important.

## Decisions for Tac

- **Unseal scheme.** Shamir shares (e.g. 3 of 5, kept in a password manager plus
  paper) mean a manual unseal after every host reboot; acceptable while nothing reads
  at runtime. Revisit auto-unseal (a static key file, or a cloud KMS) before phase 5.
  Check which seal types the chosen OpenBao release supports.
- **Where the commands live:** a new `survos/secrets-bundle` in mono, or scripts in
  this repo. The bundle is better once more than three apps use it.
- **Whether anything besides the Mac ever reads OpenBao** (CI, a second developer).
  If yes, add per-reader policies before phase 3.

## Rejected

- **Symfony's secrets vault per app.** It encrypts and commits each app's secrets,
  but every app still holds its own copy, so repetition and drift stay.
- **A shared env file exported from the shell.** Real env vars outrank every dotenv
  file in every project (see `survos-infra` notes); that breaks per-app overrides.
- **Apps reading OpenBao at boot or per request** (a custom `EnvVarLoader`). It's
  neater, but a sealed OpenBao would take every site down.

## Progress

**2026-12-04 — phase 1 started**
- `~/.ssh/config` has `Host fsn1-services` (root@178.105.254.210).
- `/opt/openbao` on fsn1-services: `compose.yaml` (container `survos_openbao`,
  `quay.io/openbao/openbao:2.7.3` pinned by digest, arm64, `network_mode: host`,
  `restart: unless-stopped`) and `config/bao.hcl` (Raft at `/srv/openbao/data`, node
  `fsn1-services`, listeners on `127.0.0.1:8200` and `100.124.73.0:8200` only).
- **TLS is a private CA, not `tailscale cert`:** the tailnet has HTTPS certificates
  turned off (`CertDomains` is null). CA and server cert are in `/opt/openbao/tls`
  (`ca.key` root-only); the server cert covers the tailnet name, `localhost`,
  `100.124.73.0` and `127.0.0.1`, and **expires 2029-03-08**. The Mac trusts it via
  `~/.config/openbao/ca.crt`:
  `export BAO_ADDR=https://fsn1-services.taile4ee61.ts.net:8200 BAO_CACERT=~/.config/openbao/ca.crt`
- Verified from the Mac: tailnet TLS verifies and `/v1/sys/health` answers
  (uninitialized, sealed); the public IP refuses connections on 8200.
- **After any restart of the container or host, OpenBao comes up sealed** and needs
  3 unseal keys. Apps don't notice (nothing reads it at runtime).
- First init's keys were printed into an agent transcript (command run in the chat
  box), so the data was wiped and Tac re-initialized in an outside terminal.
  Rule: **init, unseal and login only in a real terminal**, never through an agent.
- Initialized (5 shares, threshold 3) and unsealed.
- **Audit devices are config-only in OpenBao 2.x** (`bao audit enable` returns 400).
  `bao.hcl` declares `audit "file" "file"` → `/openbao/logs/audit.log`
  (`/srv/openbao/logs` on the host); applied with `docker kill -s HUP survos_openbao`,
  which reloads without sealing.
- `compose.yaml` runs plain `server`: the image entrypoint already adds
  `-config=/openbao/config` (the explicit flag loaded the file twice). Takes effect at
  the next restart.
- `kv/` (KV v2) enabled. `admin` policy (`path "*"`, all capabilities incl. sudo; copy
  in `/opt/openbao/policies/admin.hcl`), `userpass` auth, user `tac` with `admin`.
  Tokens last 32 days (768h), renewable.
- **Root token revoked** (11:25 UTC). Only Tac's userpass token exists. A new root
  token needs `bao operator generate-root` with 3 unseal keys, in an outside terminal.
- Interactive OpenBao work runs in a shell inside the container:
  `ssh -t fsn1-services docker exec -it survos_openbao sh`, using `bao login -no-print`
  so no token is ever printed.
- **Backups (2026-12-04):** `/opt/openbao/backup.sh`, root cron `0 2 * * *` (after the
  01:30 pgBackRest run), log `/var/log/openbao-backup.log`. It renews its own token,
  takes a Raft snapshot, verifies the snapshot's `SHA256SUMS`, uploads with a pinned
  `rclone/rclone:1.71` container to `s3:survos-pgbackrest/openbao/` (reusing pgBackRest's
  object-storage credentials, passed via a 600 env file), keeps 14 days locally in
  `/srv/openbao-backups` and 60 days remotely.
  - Token: `snapshot` policy (`sys/storage/raft/snapshot` read, renew/lookup self;
    copy in `/opt/openbao/policies/snapshot.hcl`), orphan, periodic 768h, in
    `/opt/openbao/backup/token` (root 600). Created by Tac straight into a file; never
    displayed. If the job doesn't run for 32 days the token expires: make a new one.
  - **If OpenBao is sealed, the backup fails** (logged). Check the log after a reboot.
- **Restore check:** `/opt/openbao/restore-test.sh` downloads the newest remote
  snapshot, verifies it, restores into a throwaway container with no network, and
  expects "initialized, sealed with the production keys". Passed 2026-12-04. Run
  `--full` quarterly **in a real terminal**: it also asks for 3 unseal keys and Tac's
  password and lists the mounts.
- **Mac CLI:** `brew install openbao` (2.7.3, same as the server; the Homebrew service
  is not started). `~/.zshrc` exports `BAO_ADDR` and `BAO_CACERT`, so `bao status` works
  over the tailnet with TLS verified. Log in with
  `bao login -no-print -method=userpass username=tac`; the token is kept in
  `~/.vault-token` for 32 days.
- **Phase 1 done.** Next: phase 2 (import).

**2026-12-04, afternoon — reset and one-shot bootstrap**
- Unseal keys from the second init were lost (scrolled away), so OpenBao was wiped
  and set up again with `bin/bao-bootstrap` (this repo). It writes the 5 keys to
  `~/openbao-keys.txt` (600, opened in TextEdit, deleted after "saved"), unseals with
  keys held in memory, enables `kv/`, loads both policies from
  `/opt/openbao/policies`, creates the `tac` userpass login, installs the backup token,
  and revokes root. It prints no secrets, so an agent can watch it run.
- **OpenBao 2.6+ has no unauthenticated generate-root.** The CLI uses the
  authenticated `/sys/generate-root-token`. The legacy `/sys/generate-root/*` is
  off by default (`disable_unauthed_generate_root_endpoints`, default true since
  2.5.3) and that option belongs **inside a `listener` block**, not at the top
  level. So with no valid token there's no easy way back in: keep the `tac` password
  and the unseal keys safe. `bin/bao-bootstrap-admin` only works on a listener
  that allows the legacy endpoints.
- State at 12:14 UTC: unsealed; tokens `userpass-tac` (admin) and `snapshot-cron`
  only; `kv/` mounted; backup 12:13 verified and uploaded; older backups deleted.
- Next: store the first secrets; then static auto-unseal.
- **First secrets stored (12:20 UTC):** `kv/shared/openai` and `kv/shared/mistral`
  (field `api_key`), copied from production harvest's Dokku config without printing.
  Hashes match production and local harvest. Custom metadata records `source` and
  `env_names`. Production ssai has its own OpenAI key (not in `shared/`).
- The `admin` policy lacks the `patch` capability, so `bao kv metadata patch` and
  `bao kv patch` fail with 403; use `put` until it's added.
- **Bookworm pilot (12:20 UTC), local side done.** OpenBao now also has
  `kv/shared/cerebras` and `kv/apps/bookworm/prod` (`app_secret`, `database_url`), all
  hash-checked against their sources. The manifest is **`.openbao.yaml` at the repo
  root** (not `config/secrets.yaml`, which is too close to Symfony's own
  `config/secrets/` vault), with `local` and `prod` sets.
  `bin/secrets-pull [set]` (this repo) rewrites one marked block in `.env.local`,
  removes other definitions of those names, backs up the old file to
  `~/.cache/openbao-pull/` (600, outside any repo), checks that every value parses back
  exactly and that unmanaged vars are untouched, and prints names only. On bookworm,
  Symfony's effective env (12 vars) was identical before and after, and a second run
  left the file unchanged.
- Next: `bin/secrets-push <dokku-app>` for the `prod` set (bookworm first), then more apps.
