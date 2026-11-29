# API and signed receiver protocol

The public edition uses the product's `/auth` and `/api/v1` interfaces. A named administrator can inspect the authenticated OpenAPI document at `/openapi.json`. The checked-in browser types are generated from that same document.

## Identity and mutations

- Source API keys authorize intake, not reviewer reads or human decisions.
- Named browser sessions authorize reviewer/admin operations. Mutations require matching Origin and CSRF; sensitive administration additionally requires recent passphrase reauthentication.
- New sources reveal their high-entropy credential once. Store it privately. Provider and signing keys are encrypted; read responses describe whether a key is configured without returning it.
- Versioned operations reject stale versions instead of overwriting newer work. Refresh and review before retrying a conflicting decision.

## Supported groups

| Interface | Purpose |
| --- | --- |
| `/auth/login`, `/auth/context`, `/auth/reauth`, `/auth/logout` | Named sessions and CSRF context. |
| `/api/v1/requests` and request detail/decision routes | API intake, inspection, human approval and rejection. |
| `/api/v1/webhooks/intake`, `/api/v1/webhooks/{source_id}` | Signed default/source-scoped intake. |
| `/api/v1/sources`, `/api/v1/destinations` | API/mapped source and generic HTTPS destination management. |
| `/api/v1/system/ai-config`, `/api/v1/system/provider-profiles` | Global AI configuration, encrypted model profiles and bounded probes. |
| `/api/v1/system/automation` and draft/preview/activate/suspend/compile routes | Explicit policy lifecycle and inactive text-to-policy proposals. |
| `/api/v1/system/status` | Authenticated schema, worker, queue and maintenance diagnostics. |

IMAP test routes are absent. IMAP/SMTP/Slack/Teams connector types and protocol-specific HTTP configuration fields are rejected. Historical schema columns do not expand the supported HTTP contract.

## Inbound HMAC

Sign the exact UTF-8 request body bytes. Send `X-Timestamp`, `X-Nonce` and `X-Signature`. The canonical preimage is:

```text
timestamp + "." + nonce + "." + raw_body
```

The signature is lowercase `sha256=` followed by HMAC-SHA256 in hexadecimal. Timestamps have a five-minute acceptance window; durable nonces reject replay. Source-specific configured keys and mappings determine the accepted source and canonical intake fields. Re-serializing JSON after signing changes its bytes and invalidates the signature.

## Outbound HMAC

Approved canonical body bytes are immutable for the delivery. The receiver gets `X-Delivery-ID`, `X-Timestamp`, `X-Key-ID`, `X-Signature` and an idempotency key. Sign/verify:

```text
timestamp + "." + delivery_id + "." + raw_body
```

Human-approved payloads use schema version 1; policy approvals use version 2 with `approval_mode` and `approval_policy_revision`. Verify against the actual contract before accepting automated payloads. Neither metadata-only payloads nor a signing key authorize sharing request text.

Receivers must enforce their claimed deduplication horizon and provide evidence for uncertain outcomes. A generic successful TCP/TLS connection or ping is not proof of business processing. Do not claim exactly-once behavior for arbitrary receivers.
