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
