# Operations, local setup and recovery

## Fresh local installation

Use the root README commands on a new clone with a distinct Compose project. `bootstrap_local.py` creates independent random source, signing, CSRF, encryption and role values in `.local/local.env`. It does not print or rotate them. Existing configuration is returned unchanged. Keep it and the database volume backed up privately; Git cannot restore configuration stored in PostgreSQL or recover an encryption key.

The base Compose graph starts PostgreSQL, migrations, restricted-role provisioning, API and both workers in order. The optional `operator` service uses the migration-owner connection for trusted terminal operations only. The API and workers retain restricted roles. Create the named owner with the operator command in the README; choose and confirm the account passphrase privately.

The local override allows HTTP cookies only with `AIRR_ENV=local`, and the API remains bound to loopback. Do not use this override behind a public proxy. A production installation needs HTTPS and the base Secure-cookie configuration, a narrow trusted-proxy list, appropriately configured secrets, monitoring and recovery acceptance.

## Safe upgrades

Record the image revision, migration head, Compose project, override files and persistent volumes. Back up the database and keys before migration and verify restoration into a separate empty database. Preserve all existing credentials and the durable dedupe key. Review schema compatibility before rolling back code; an old image against a new schema is not a recovery procedure.

Do not use `down -v`, global Docker pruning, destructive downgrades or an old dump over a live database. Role provisioning is intended for a reviewed installation with matching credentials, not an ad-hoc way to repair production permission errors.

## Webhook delivery

Generic HTTPS webhooks require an approved host, signing key, enabled destination and explicit payload policy. `metadata_only` is the conservative default. Sharing subject/message requires an explicit field allowlist and sharing basis. External delivery also requires the deployment's opt-in flag. Test only an authorized receiver with synthetic data.

Human-approved payloads retain schema version 1. Policy-approved payloads use schema version 2 with approval provenance. The approved canonical bytes and delivery ID remain stable. HMAC timestamp/signature refresh per attempt. Receiver idempotency and its retention horizon must be proven before claiming safe retries. Ambiguous outcomes stop for evidence-based reconciliation; a timeout or generic 5xx does not prove that nothing was processed.

The automated TLS fixture validates real encrypted transport and signatures with test-only local address routing. It is not proof of delivery to Slack, Teams, email or a live customer endpoint. Those native connectors are not included in this edition.

## Backup, retention and health

The included backup/restore and maintenance utilities require operator-owned configuration outside Git. A verified backup receipt means an independent restore matched the schema and row counts, not merely that a dump file exists. Backup status remains unverified until such a receipt is produced. Do not create a synthetic success receipt to clear a warning.

Retention is a separate restricted-role operation requiring an approved policy. Local bootstrap does not approve deletion or install timers. Choose the text-retention period, legal holds, backup lifecycle and off-server storage before customer operation. Never reuse an unrelated project's maintenance state directory or user-service configuration.

Runtime readiness is `/health/ready`; admin diagnostics include current worker heartbeats and schema compatibility. Interpret the operational warnings honestly. A running container alone does not establish a complete or recoverable deployment.
