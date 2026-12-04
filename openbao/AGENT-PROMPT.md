# Prompt: working with secrets via OpenBao

Paste this into a Claude Code session (written for `~/symfony/ai/demo`; works for any app
by changing the paths in "This app").

---

You're working in an app whose secrets (API keys, tokens, DSNs with passwords) live in
Survos's **OpenBao** server. The app still reads a normal `.env.local`; OpenBao is only
where the values come from. Follow these rules exactly.

## Hard rules

1. **Never print, echo, log, or paste a secret value**: not in commands, output, commit
   messages, files you show, or your replies. Compare values by hash only:
   `php -r 'echo substr(hash("sha256", rtrim(stream_get_contents(STDIN), "\n")), 0, 10);'`
2. **Never `cat`, `grep`, `head` or read `.env.local` in a way that shows values.** To list
   names: `php -r 'require "vendor/autoload.php"; foreach ((new Symfony\Component\Dotenv\Dotenv())->parse(file_get_contents(".env.local")) as $k => $v) echo "$k\n";'`
3. **Never run** `bao operator init`, `bao operator generate-root`, `bao operator unseal`,
   `bao login` (without `-no-print`), `bao token create` (without sending `-field=token`
   straight into a file or pipe), or `bao kv get` without `-field=… | <hash or pipe>`.
   Login and unsealing are Tac's job; if `bao` says "permission denied" or "sealed", stop
   and ask Tac.
4. **Never change an existing stored value** (`bao kv put` on a path/field that already
   holds a different value) without Tac saying so. Values in `shared/` are used by many
   apps. If a stored value seems wrong, report the path and both hashes and ask.
5. **Never commit `.openbao.yaml` into `~/symfony/ai`**: it's a fork of `symfony/ai`
   (upstream), so this app's manifest is kept privately (see below).
6. Don't run `bin/console debug:dotenv` or `bin/console debug:container --env-vars`; they
   print values.

## Connection

The `bao` CLI is installed on this Mac. Before any `bao` command:

```bash
export BAO_ADDR=https://fsn1-services.taile4ee61.ts.net:8200
export BAO_CACERT=$HOME/.config/openbao/ca.crt
```

Tac's login token is in `~/.vault-token`; `bao` uses it automatically. Check it with
`bao token lookup -format=json | python3 -c 'import json,sys; d=json.load(sys.stdin)["data"]; print(d["display_name"], d["policies"])'`
(prints the login name and policies, not the token).

## This app

- App folder: `~/symfony/ai/demo`
- Manifest (names and paths only, no values): `~/sites/docker/openbao/symfony-ai-demo.yaml`.
  Other apps keep it in the repo as `.openbao.yaml`.
- Format: `ENV_NAME: <path>#<field>` under a `local:` set (for `.env.local`) and a `prod:`
  set (for Dokku), e.g. `OPENAI_API_KEY: shared/openai#api_key`.
- Secrets are under the `kv/` mount: `shared/<service>` for keys several apps use (openai,
  mistral, cerebras, gemini, huggingface, anthropic, …); `apps/<app>/{core,local,prod}` for
  one app's own.

## Using the keys

From the app folder:

```bash
~/sites/docker/bin/secrets-pull          # writes the manifest's "local" set into .env.local
```

It rewrites one marked block (`###> openbao … ###< openbao ###`), removes other
definitions of those names, backs up the old file to `~/.cache/openbao-pull/`, checks every
value round-trips, and prints names with added/unchanged/CHANGED, never values. Run it
after any change to the manifest or to OpenBao. A `CHANGED` line means the app's behaviour
may change: say which names changed and why.

## Setting (adding) a key

1. See what exists, by name: `bao kv list -mount=kv shared/` and `bao kv list -mount=kv apps/`.
2. **Already stored?** Check by hash whether the value is already somewhere before adding it.
   Reuse that path rather than creating a duplicate.
3. **New value:** store it from its source without it ever reaching the screen, reading
   the value from stdin:
   ```bash
   <command that outputs the value> | bao kv put -mount=kv shared/<service> api_key=-
   bao kv metadata put -mount=kv -custom-metadata=source="<where it came from>" shared/<service>
   ```
   If the path already exists with other fields, `kv put` replaces the whole entry. Read the
   existing fields first (by name only, with `-format=json | python3 … keys`) and include them,
   or ask Tac to add the `patch` capability so `bao kv patch` works.
   If Tac gives you a new key, ask Tac to run the `kv put` themselves rather than pasting the
   key into the conversation.
4. Add the name to the manifest (`ENV_NAME: shared/<service>#api_key` under `local:`), then
   run `secrets-pull`.
5. Verify: hash of `bao kv get -mount=kv -field=api_key shared/<service>` equals the hash of
   the value in `.env.local`, and the app still boots (`bin/console about`).
6. To check a key actually works, call the provider's cheapest authenticated endpoint with the
   key passed on stdin, printing only the HTTP status, e.g.:
   ```bash
   bao kv get -mount=kv -field=api_key shared/openai | php -r 'echo "Authorization: Bearer ".rtrim(stream_get_contents(STDIN),"\n");' \
     | curl -sS -o /dev/null -w '%{http_code}\n' -H @- https://api.openai.com/v1/models
   ```

## More

Plan, design and history: `~/sites/docker/OPENBAO-PLAN.md`. Tools: `~/sites/docker/bin/`
(`secrets-pull`, `openbao-onboard` for mapping a whole app, `bao-bootstrap` for setting up an
empty server; don't run that one).
