import { useState, type FormEvent } from "react";
import { useQuery } from "@tanstack/react-query";
import { api, type Source } from "../api/client";
import { Alert, Field, Panel, useSecured, value } from "../components/common";
import { DataTable, type TableColumn } from "../components/DataTable";
import { KeyRevealBanner } from "../components/KeyRevealBanner";
import {
  buildSourceConnectorPayloads,
  EMPTY_SOURCE_CONNECTOR_DRAFT,
  SourceConnectorFields,
  SourceConnectorForm,
  type SourceConnectorDraft,
} from "../components/sources/SourceForms";
import { StatusBadge } from "../components/StatusBadge";
import { useToast } from "../components/ToastProvider";
import { useLocale } from "../i18n";

export function SourcesPage() {
  const { t } = useLocale();
  const secure = useSecured();
  const notify = useToast();
  const sources = useQuery({ queryKey: ["sources"], queryFn: api.sources });
  const [draft, setDraft] = useState<SourceConnectorDraft>(
    EMPTY_SOURCE_CONNECTOR_DRAFT,
  );
  const [revealed, setRevealed] = useState<{
    secret: string;
    label: string;
  } | null>(null);
  const [selectedConnector, setSelectedConnector] = useState<Source | null>(
    null,
  );
  const [createError, setCreateError] = useState<unknown>(null);

  function create(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setCreateError(null);
    const form = event.currentTarget;
    const built = buildSourceConnectorPayloads(draft);
    const body = {
      source_id: value(form, "identifier"),
      name: value(form, "name"),
      ...built,
    };
    secure(async () => {
      try {
        const result = await api.createSource(body);
        setRevealed({ secret: result.api_key, label: "key" });
        form.reset();
        setDraft(EMPTY_SOURCE_CONNECTOR_DRAFT);
        await sources.refetch();
        notify(t("saved"));
      } catch (err) {
        setCreateError(err);
        throw err;
      }
    });
  }

  const columns: TableColumn<Source>[] = [
    {
      key: "identifier",
      header: t("identifier"),
      render: (source) => <code>{source.id}</code>,
    },
    {
      key: "name",
      header: t("name"),
      render: (source) => (
        <div>
          <strong>{source.name}</strong>
          <div className="actions">
            <StatusBadge value={source.connector_type ?? "api_webhook"} />
            {source.connector_type === "mapped_webhook" &&
              source.field_mapping &&
              Object.keys(source.field_mapping).length > 0 && (
                <small className="muted-note">
                  {Object.values(source.field_mapping).join(" · ")}
                </small>
              )}

          </div>
        </div>
      ),
    },
    {
      key: "status",
      header: t("status"),
      render: (source) => (
        <StatusBadge value={source.enabled ? "enabled" : "disabled"} />
      ),
    },
    {
      key: "webhook",
      header: t("webhookSigning"),
      render: (source) =>
        source.webhook_secret_configured ? (
          <div className="actions">
            <StatusBadge value="CONFIGURED" />
            {source.webhook_key_id && <code>{source.webhook_key_id}</code>}
          </div>
        ) : (
          <span className="muted-note">{t("webhookEnvFallback")}</span>
        ),
    },
    {
      key: "confirm",
      header: t("confirm"),
      className: "actions",
      render: (source) => (
        <>
          <button
            type="button"
            onClick={() =>
              secure(async () => {
                await api.sourceAction(
                  source.id,
                  source.version,
                  source.enabled ? "disable" : "enable",
                );
                await sources.refetch();
                notify(t("saved"));
              })
            }
          >
            {t(source.enabled ? "disable" : "enable")}
          </button>
          <button
            type="button"
            onClick={() => setSelectedConnector(source)}
          >
            {t("connectorSettings")}
          </button>
          <button
            type="button"
            onClick={() =>
              secure(async () => {
                const result = await api.sourceAction(
                  source.id,
                  source.version,
                  "rotate",
                );
                if (
                  typeof result.data === "object" &&
                  result.data !== null &&
                  "api_key" in result.data &&
                  typeof result.data.api_key === "string"
                )
                  setRevealed({ secret: result.data.api_key, label: "key" });
                await sources.refetch();
                notify(t("saved"));
              })
            }
          >
            {t("rotate")}
          </button>
          <button
            type="button"
            onClick={() =>
              secure(async () => {
                const res = await api.rotateSourceWebhookSecret(
                  source.id,
                  source.version,
                );
                setRevealed({
                  secret: res.webhook_secret,
                  label: "webhookSecretReveal",
                });
                await sources.refetch();
                notify(t("saved"));
              })
            }
          >
            {t("rotateWebhookSecret")}
          </button>
          {source.webhook_secret_configured && (
            <button
              type="button"
              onClick={() =>
                secure(async () => {
                  await api.clearSourceWebhookSecret(source.id, source.version);
                  await sources.refetch();
                  notify(t("saved"));
                })
              }
            >
              {t("clearWebhookSecret")}
            </button>
          )}

        </>
      ),
    },
  ];

  return (
    <Panel title="sources">
      <KeyRevealBanner
        secret={revealed?.secret ?? null}
        label={revealed?.label}
        onDismiss={() => setRevealed(null)}
      />
      <form className="stack" onSubmit={create}>
        <div className="filters">
          <Field label="identifier">
            <input
              name="identifier"
              pattern="[a-z0-9][a-z0-9_-]{0,49}"
              required
            />
          </Field>
          <Field label="name">
            <input name="name" required maxLength={80} />
          </Field>
          <SourceConnectorFields
            draft={draft}
            onChange={(patch) => setDraft((prev) => ({ ...prev, ...patch }))}
          />
        </div>
        <Alert error={createError} />
        <button className="primary">{t("create")}</button>
      </form>
      <Alert error={sources.error} />

      <DataTable
        columns={columns}
        rows={sources.data?.items}
        getKey={(s) => s.id}
        loading={sources.isPending}
      />
      {selectedConnector && (
        <SourceConnectorForm
          key={`src-conn-${selectedConnector.id}-v${selectedConnector.version}`}
          target={selectedConnector}
          onCancel={() => setSelectedConnector(null)}
          onSaved={async () => {
            setSelectedConnector(null);
            await sources.refetch();
          }}
        />
      )}
    </Panel>
  );
}
