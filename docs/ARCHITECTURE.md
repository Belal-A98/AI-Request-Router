# Architecture and engineering decisions

The public edition is one modular application. HTTP routers validate identity and input; domain services own transactions; workers perform provider and receiver calls outside database locks and finalize only under current ownership.

```mermaid
flowchart LR
    A[API or signed webhook] --> B[Durable intake and job]
    B --> C[Classification worker]
    C --> D[Rules or configured AI profile]
    D --> E[Review policy]
    E --> F[Human review]
    E --> G[Explicit scoped policy approval]
    F --> H[Immutable delivery payload]
    G --> H
    H --> I[Delivery worker]
    I --> J[Internal record or signed HTTPS webhook]
    K[React console] --> F
    K --> E
    B --- L[(PostgreSQL)]
    H --- L
```

## Ownership and concurrency

`product/src/airr/modules` groups intake, authentication, classification, automation, reviews and delivery by responsibility. SQLAlchemy services and versioned Alembic migrations preserve the database contract. API, worker and retention roles receive separate bounded permissions; runtime code does not use the migration owner's role.

Workers claim work with leases and tokens. Finalization checks ownership and versions, so a stale worker cannot overwrite a newer decision. Classification reserves budget before a network call and settles durable reservations. Approval and outbox creation happen atomically. The delivery worker commits intent before sending; a potentially accepted but uncertain external outcome becomes reconciliation work rather than a silent retry.

## Explicit decision authority

A model returns a validated proposal, not an authorization. Human review is the default. Operators save a policy draft, preview the exact revision and activate it explicitly. Any matching manual rule wins over automatic rules. Model fallback or a changed configuration cannot silently broaden automatic approval. Human and policy approvals have distinct provenance.

Provider endpoints use guarded transport and bounded reads. Keys are encrypted with deployment-owned material. Category and profile instructions are administrator configuration; the shipped templates describe only the generic JSON protocol. Descriptions of model capabilities and confidence values are not benchmarks.

## Boundaries and compatibility

The supported inbound types are `api_webhook` and `mapped_webhook`; the supported network destination is `webhook`. Deferred connector implementation is excluded even though historical database columns remain for migration continuity. Unsupported HTTP types are rejected, not hidden behind inactive UI controls.

The public edition keeps `/auth` and `/api/v1` contracts and the existing human/policy payload versions. Earlier sample `/api` endpoints are not compatibility aliases. Start with a fresh database and distinct Compose project. Do not mount a private deployment's database or keys into a public demo.

## Evaluation and operations

Tests cover restricted roles, populated upgrades, competing claims, review races, budget reservations, provider failures, policy precedence, protocol signing and browser behavior. A local TLS transport test uses test-only address routing and a temporary certificate; it is not certification of a live Internet receiver. Synthetic fixtures, mocked provider tests and optional live-provider acceptance are reported separately.

This repository provides mechanisms and reproducible checks, not a claim of certified security or guaranteed model quality. Customer acceptance should measure representative data, latency, failure modes, receiver behavior, backup recovery and the actual operational environment.
