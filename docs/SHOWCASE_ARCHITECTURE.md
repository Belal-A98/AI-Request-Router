# Public workspace: architecture and tradeoffs

The public application is a focused vertical slice of request triage. Its purpose is to make implementation decisions inspectable and its behavior reproducible.

```mermaid
flowchart LR
    A[English browser console] --> B[Session and same-origin API]
    B --> C[Typed input contracts]
    C --> D[Transactional workflow service]
    D --> E[Deterministic classification]
    E --> F[Review policy]
    F --> G[Human review or explicit policy approval]
    G --> H[Internal outbox and event journal]
    D --> I[(SQLite)]
    H --> I
```

## Responsibilities

| Module | Responsibility |
| --- | --- |
| `contracts.py` | Normalization, bounded fields and policy shape. |
| `engine.py` | Pure classification and manual-first decision evaluation. |
| `store.py` | Transactions, replay checks, state changes, revisions and internal delivery. |
| `auth.py` | Password verification, bounded local sessions and login throttling. |
| `app.py` | HTTP boundary, Origin/CSRF checks and error mapping. |
| `static/` | Accessible native forms/dialogs, text-only rendering and responsive layout. |

## Decision consistency

SQLite `BEGIN IMMEDIATE` serializes write transactions. A reviewer supplies the version they inspected. The service checks that version and pending state inside the transaction. A successful approval records the internal payload, state transition and journal events together. A competing reviewer receives a conflict. A write failure rolls the whole decision back.

The unique external identifier binds to a hash of the normalized input. A replay returns the existing request and does not re-run policy evaluation. Reusing the identifier with different input returns a conflict. The unique delivery/request association provides a second duplicate guard.

## Explicit automation

Draft and active policy documents are separate. Saving increments the version and invalidates prior preview evidence. A preview is tied to the saved version and authenticated session for 30 minutes; it does not create a request or delivery. Activation retains an immutable-by-application revision. New requests evaluate the active document. A manual phrase match always overrides automatic approval; otherwise category, priority and the score threshold must all match.

This small policy language accepts no code, regular expressions, tools or arbitrary model output. It intentionally keeps the decision surface easy to inspect. Phrase matching does not guarantee detection of sensitive intent.

## Security boundaries

All data endpoints require a session. Mutations additionally require a matching Origin and per-session CSRF token. Session identifiers are random and hashed before the in-memory lookup; the password is verified with scrypt and constant-time comparison. Passwords and session values do not enter the database. Login attempts, sessions, inputs and listing sizes have bounds.

The server listens on loopback and rejects unexpected Host values to reduce DNS-rebinding exposure. Browser assets are local, CSP disallows inline scripts, and untrusted fields are rendered using DOM text nodes. These controls do not replace production identity, HTTPS, retention, monitoring or security review.

## Why this scope?

- SQLite and immediate classification make the sample runnable without infrastructure or a paid account. They do not reproduce distributed jobs.
- A deterministic classifier makes tests reproducible and avoids distributing provider instructions or making unverifiable model claims.
- A single local operator keeps the identity boundary small; it is not a role-based enterprise deployment.
- An internal outbox exposes transaction design without sending real messages or introducing uncertain external outcomes.
- Plain browser modules remove a build step while retaining modular backend code and genuine end-to-end tests.

To discuss in a technical interview: trace a request through `create`, explain the stale-version check in `decide`, show the concurrent-review test, then describe which guarantees would need redesign for a distributed production deployment.
