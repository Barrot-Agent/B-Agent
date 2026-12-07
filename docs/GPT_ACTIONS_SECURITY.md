# GPT Actions connection contract

Status: server-side boundary implemented and tested. The public leg (tunnel or
public host with DNS + TLS) is NOT established in this environment — no
`cloudflared`, no `ngrok`, no running tunnel was found. Do not register a URL
with the GPT builder until that leg exists.

## What the server enforces

| Check | Behaviour | Code |
| --- | --- | --- |
| API key unset | data routes refuse; process refuses to start | 503 |
| missing / wrong key | rejected, `WWW-Authenticate: Bearer` | 401 |
| body over 64 KiB | rejected before reading the rest | 413 |
| non-JSON content type | rejected | 415 |
| invalid JSON / non-object | rejected as JSON, no traceback | 400 |
| missing Content-Length | rejected | 411 |
| rate limit (default 60/60 s) | rejected with `Retry-After` | 429 |
| write content | `inbound.gate` runs before GitHub | 403 |
| `/health`, `/openapi.json` | public by design | 200 |

Accepted headers: `Authorization: Bearer <key>` or `X-API-Key: <key>`.

Ordering is fixed and test-locked: auth → rate → body validation → inbound
gate → GitHub service. A refusal never reaches the service.

## Start it locally

```bash
export GPT_ACTIONS_API_KEY="$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')"
python3 scripts/run_gpt_api.py
```

The same value goes into the GPT's Action authentication setting (API key,
Bearer). Never commit it.

In-process TLS (optional):

```bash
export GPT_API_TLS_CERT=/path/fullchain.pem
export GPT_API_TLS_KEY=/path/privkey.pem
```

Without both, the server prints a warning: a TLS-terminating tunnel or reverse
proxy is then mandatory, because GPT Actions calls https only.

## The missing public leg

One of these must be supplied before the GPT can reach the server:

1. A tunnel binary and an outbound connection (for example `cloudflared tunnel
   --url http://127.0.0.1:8502`), with the resulting https hostname registered
   in the GPT's OpenAPI schema `servers` field.
2. A public host with a DNS name and a certificate, reached through the repo's
   existing deploy path.

Neither exists in this container. This is a named gap, not an assumption.

## Verified quick tunnel (2026-11-20)

Container: Linux aarch64 (glibc 2.41). Binary:
`~/.local/bin/cloudflared` 2026.11.1 (arm64), installed from the official
release. No account is required for a quick tunnel.

What was run:

```bash
# 1. API key (generated once, never printed, never committed)
mkdir -p ~/.config/barrot && umask 077
python3 -c 'import secrets; print(secrets.token_urlsafe(32))' \
  > ~/.config/barrot/gpt_actions_api_key
chmod 600 ~/.config/barrot/gpt_actions_api_key

# 2. API server, token from gh (value never echoed)
cd /root/barrot/Barrot-Agent
env GPT_ACTIONS_API_KEY="$(cat ~/.config/barrot/gpt_actions_api_key)" \
    GITHUB_TOKEN="$(gh auth token)" \
    GITHUB_DEFAULT_OWNER=Barrot-Agent GITHUB_DEFAULT_REPO=B-Agent \
    GPT_API_HOST=127.0.0.1 GPT_API_PORT=8502 \
    nohup python3 -u scripts/run_gpt_api.py > /tmp/opencode/gpt_api.log 2>&1 &

# 3. Quick tunnel
nohup ~/.local/bin/cloudflared tunnel --url http://127.0.0.1:8502 \
  --no-autoupdate --loglevel info > /tmp/opencode/cloudflared.log 2>&1 &
grep -oE 'https://[a-z0-9-]+\.trycloudflare\.com' /tmp/opencode/cloudflared.log
```

Current URL (ephemeral, changes on restart):
`https://vast-ball-alert-offshore.trycloudflare.com`

Schema URL to import into the GPT builder:
`https://vast-ball-alert-offshore.trycloudflare.com/openapi.json`

Authentication setting: API key, auth type Bearer. The value is the contents of
`~/.config/barrot/gpt_actions_api_key`. Read it locally with `cat`; it is not in
this repository.

### Acceptance matrix (measured through the public URL)

| Request | Result |
| --- | --- |
| `GET /health` no key | 200 `{"status":"ok"}` |
| `GET /issues` no key | 401 `missing API key` |
| `GET /openapi.json` | 200, `security=[{bearerAuth: []}]`, scheme bearer |
| `GET /issues` with key | 200, real issue list from GitHub |
| `POST /issues` no key | 401 |
| `POST /issues` with key, denied text | 403, `SECRET_READ`, `executed=False` |
| `POST /issues` with key, benign text | 201, issue #1680 created |
| `GET /issues/1680` with key | 200, state open, then state closed |
| cleanup | issue #1680 closed with `gh` |

Audit log lines confirm the routing: 401 missing key, 403 SECRET_READ, 201
create, 200 reads. No bodies, headers or keys are logged.

### Limits, stated

- Quick tunnels have no uptime guarantee and a new hostname on every restart.
  Re-import the schema URL (or use a named tunnel) after a restart.
- TLS terminates at Cloudflare's edge; Cloudflare can see request plaintext
  before it is forwarded to cloudflared. For threat models where that is not
  acceptable, use a named tunnel with your own domain and pinned access, or a
  reverse proxy you control.
- The API key is the only caller identity. Rotate it if it is exposed:
  regenerate the file, restart the server, update the GPT Action setting.
- `run_server` still serves plain HTTP on loopback; the tunnel is what makes it
  https to the outside.
