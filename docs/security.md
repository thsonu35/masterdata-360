# Security: API-key authentication

Every `/api/v1/ingestion/...` endpoint requires an API key when
keys are configured. Each source system gets its **own** key, so a
leaked key can be rotated or revoked for one system without
disturbing the others, and writes are attributable to the system
that made them. The root (`/`), `/health`, `/ready` and `/metrics` endpoints stay
public so load balancers, container healthchecks and Prometheus
can probe them; see [observability.md](observability.md).

## Configuring keys

Set `API_KEYS` in the environment (or `.env`) as comma-separated
`source_system:key` pairs:

```bash
API_KEYS=crm:<crm-key>,erp:<erp-key>
```

Generate a long random key per source system:

```bash
python -c "import secrets; print(secrets.token_urlsafe(32))"
```

Rules enforced at startup:

- Keys must be at least 16 characters; malformed entries and
  duplicate source systems abort startup with a clear error
  (the key values themselves are never printed or logged).
- `APP_ENV=production` **refuses to start** without `API_KEYS`.
- With no keys configured outside production, authentication is
  disabled and startup logs a loud warning. That mode exists for
  local development and tests only — never expose an instance
  running that way.

In the Docker stack, put `API_KEYS=...` in the `.env` file next to
`docker-compose.yml`; it is passed through to the API container.

## Calling the API

Send the key in the `X-API-Key` header:

```bash
curl -X POST http://127.0.0.1:8000/api/v1/ingestion/customers \
  -H "Content-Type: application/json" \
  -H "X-API-Key: <crm-key>" \
  -d '{"source_system": "crm", "source_record_id": "CUST-1001",
       "customer": {"customer_name": "Acme Traders",
                    "customer_type": "business"}}'
```

Responses:

| Situation                                        | Status |
| ------------------------------------------------ | ------ |
| Missing or unknown key                           | `401`  |
| Valid key, but payload `source_system` is another system's | `403` |
| Valid key for the payload's `source_system`      | normal |

A `401` carries `WWW-Authenticate: X-API-Key` and deliberately
does not say whether the key was missing or simply wrong. The
source-system binding on writes stops one upstream system from
injecting records that claim to come from another.

Reads and steward actions (list, stats, duplicates, approval)
accept any valid key today. Per-user steward accounts and
read-scoping per source system are future work; until then, treat
every issued key as trusted to read staged data, and only issue
keys to systems that need them.

## Handling keys

- Store keys in the environment or a secret manager — never in
  source control, tickets or chat. `.env` is git-ignored and
  docker-ignored for this reason.
- Rotate by issuing a new key for the source system, updating the
  client, then removing the old value and restarting the API.
- Revoke a compromised key by removing its pair (or replacing the
  value) and restarting; other source systems are unaffected.
- Always serve the API over TLS outside a trusted local network —
  API keys are bearer credentials and are only as safe as the
  transport carrying them.
