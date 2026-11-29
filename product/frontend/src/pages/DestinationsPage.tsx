import { useState, type FormEvent } from "react";
import { useQuery } from "@tanstack/react-query";
import {
  api,
  type Destination,
  type DestinationPingResult,
} from "../api/client";
import { Alert, Field, Panel, useSecured, value } from "../components/common";
import { DataTable, type TableColumn } from "../components/DataTable";
import { DestinationConnectorFields as ConnectorFields, DestinationConnectorForm, DestinationSecurityForm, buildDestinationConnectorConfig as buildConnectorConfigPayload, EMPTY_DESTINATION_DRAFT as EMPTY_DRAFT, type DestinationConnectorDraft as ConnectorDraft } from "../components/destinations/DestinationForms";
import { StatusBadge } from "../components/StatusBadge";
import { useToast } from "../components/ToastProvider";
import { useLocale } from "../i18n";

export function DestinationsPage() {
  const { t } = useLocale();
  const secure = useSecured();
  const notify = useToast();
  const destinations = useQuery({
    queryKey: ["destinations"],
    queryFn: api.destinations,
  });
  const [draft, setDraft] = useState<ConnectorDraft>(EMPTY_DRAFT);
  const [policy, setPolicy] = useState<"metadata_only" | "approved_details">(
    "metadata_only",
  );
  const [selectedProof, setSelectedProof] = useState<Destination | null>(null);
  const [selectedSecurity, setSelectedSecurity] = useState<Destination | null>(
    null,
  );
  const [selectedConnector, setSelectedConnector] =
    useState<Destination | null>(null);
  const [pingReport, setPingReport] = useState<{
    name: string;
    result: DestinationPingResult;
  } | null>(null);

  function create(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const shared_fields: Record<string, boolean> =
      policy === "approved_details"
        ? {
            subject: value(form, "subject") === "on",
            message: value(form, "message") === "on",
          }
        : {};
    const rawSecret = value(form, "signing_secret").trim();
    const body = {
      name: value(form, "name"),
      url: draft.url.trim() || undefined,
      secret_ref: value(form, "secret").trim() || undefined,
      signing_secret: rawSecret || undefined,
      host_approved: value(form, "host_approved") === "on",
      connector_type: draft.connectorType,
      connector_config: buildConnectorConfigPayload(draft),
      payload_policy: policy,
      shared_fields,
      sharing_basis: value(form, "basis") || undefined,
    };
    secure(async () => {
      await api.createDestination(body);
      form.reset();
      setDraft(EMPTY_DRAFT);
      setPolicy("metadata_only");
      await destinations.refetch();
      notify(t("saved"));
    });
  }

  function proof(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!selectedProof) return;
    const form = event.currentTarget;
    const body = {
      expected_version: selectedProof.version,
      supported: value(form, "supported") === "on",
      proof_ref: value(form, "proof"),
      dedupe_retention_seconds: Number(value(form, "days")) * 86400,
    };
    secure(async () => {
      await api.proof(selectedProof.id, body);
      setSelectedProof(null);
      await destinations.refetch();
      notify(t("saved"));
    });
  }

  function runPing(dest: Destination) {
    secure(async () => {
      const result = await api.pingDestination(dest.id);
      setPingReport({ name: dest.name, result });
      notify(t(result.ok ? "pingOk" : "saved"));
    });
  }

  const columns: TableColumn<Destination>[] = [
    {
      key: "name",
      header: t("name"),
      render: (d) => (
        <div>
          <strong>{d.name}</strong>
          <div className="actions">
            <StatusBadge value={d.connector_type ?? "webhook"} />
            <small className="muted-note">
              {t("revisionLabel")}: <code>r{d.revision}</code>
            </small>
          </div>
        </div>
      ),
    },
    {
      key: "status",
      header: t("status"),
      render: (d) => (
        <StatusBadge value={d.enabled ? "enabled" : "disabled"} />
      ),
    },
    {
      key: "host_signing",
      header: t("hostApproval"),
      render: (d) => (
        <div className="actions">
          <StatusBadge value={d.host_approved ? "approved" : "unapproved"} />
          <StatusBadge
            value={d.signing_configured ? "CONFIGURED" : "aiKeyMissing"}
          />
        </div>
      ),
    },
    {
      key: "shared",
      header: t("shared"),
      render: (d) =>
        t(d.payload_policy === "metadata_only" ? "metadata" : "details"),
    },
    {
      key: "proof",
      header: t("proof"),
      render: (d) => <StatusBadge value={d.receiver_idempotency_capability} />,
    },
    {
      key: "confirm",
      header: t("confirm"),
      className: "actions",
      render: (d) => (
        <>
          <button
            type="button"
            onClick={() =>
              secure(async () => {
                await api.destinationAction(d.id, d.version, !d.enabled);
                await destinations.refetch();
                notify(t("saved"));
              })
            }
          >
            {t(d.enabled ? "disable" : "enable")}
          </button>
          <button
            type="button"
            onClick={() => {
              setSelectedProof(null);
              setSelectedConnector(null);
              setSelectedSecurity(d);
            }}
          >
            {t("securitySettings")}
          </button>
          <button
            type="button"
            onClick={() => {
              setSelectedProof(null);
              setSelectedSecurity(null);
              setSelectedConnector(d);
            }}
          >
            {t("connectorSettings")}
          </button>
          <button
            type="button"
            onClick={() => {
              setSelectedSecurity(null);
              setSelectedConnector(null);
              setSelectedProof(d);
            }}
          >
            {t("proof")}
          </button>
          <button type="button" onClick={() => runPing(d)}>
            {t("pingTest")}
          </button>
        </>
      ),
    },
  ];

  return (
    <Panel title="destinations">
      <form className="stack" onSubmit={create}>
        <div className="filters">
          <Field label="name">
            <input name="name" required maxLength={80} />
          </Field>
          <ConnectorFields
            draft={draft}
            onChange={(patch) => setDraft((prev) => ({ ...prev, ...patch }))}
          />
          {draft.connectorType === "webhook" && (
            <>
              <Field label="secretRef">
                <input name="secret" maxLength={80} />
              </Field>
              <Field label="signingSecret">
                <input
                  name="signing_secret"
                  type="password"
                  autoComplete="new-password"
                  minLength={32}
                  maxLength={512}
                />
              </Field>
            </>
          )}
          <Field label="hostApproved">
            <input name="host_approved" type="checkbox" />
          </Field>
          <Field label="shared">
            <select
              value={policy}
              onChange={(e) =>
                setPolicy(
                  e.target.value === "approved_details"
                    ? "approved_details"
                    : "metadata_only",
                )
              }
            >
              <option value="metadata_only">{t("metadata")}</option>
              <option value="approved_details">{t("details")}</option>
            </select>
          </Field>
        </div>
        {policy === "approved_details" && (
          <div className="filters">
            <Field label="subject">
              <input name="subject" type="checkbox" />
            </Field>
            <Field label="message">
              <input name="message" type="checkbox" />
            </Field>
            <Field label="sharing">
              <input name="basis" required minLength={8} maxLength={200} />
            </Field>
          </div>
        )}
        <button className="primary">{t("create")}</button>
      </form>
      <Alert error={destinations.error} />
      {pingReport && (
        <div
          role="status"
          className={pingReport.result.ok ? "proposal" : "probe-failure"}
        >
          <div className="actions">
            <strong>{pingReport.name}</strong>
            <StatusBadge value={pingReport.result.ok ? "VALID" : "FAILED"} />
            <span>{t(pingReport.result.ok ? "pingOk" : "pingFailed")}</span>
            <button type="button" onClick={() => setPingReport(null)}>
              {t("dismiss")}
            </button>
          </div>
          <p className="proposal-tags">
            {t("aiLatency")}: {pingReport.result.latency_ms} ms آ·{" "}
            {t(pingReport.result.signed_probe ? "signedProbe" : "unsignedProbe")}
            {pingReport.result.status_code !== null &&
            pingReport.result.status_code !== undefined
              ? ` آ· HTTP ${pingReport.result.status_code}`
              : ""}
            {pingReport.result.resolved_ip
              ? ` آ· ${t("resolvedIp")}: ${pingReport.result.resolved_ip}`
              : ""}
            {pingReport.result.error_code
              ? ` آ· ${pingReport.result.error_code}`
              : ""}
          </p>
        </div>
      )}
      <DataTable
        columns={columns}
        rows={destinations.data?.items}
        getKey={(d) => d.id}
        loading={destinations.isPending}
      />
      {selectedSecurity && (
        <DestinationSecurityForm
          key={`sec-${selectedSecurity.id}-v${selectedSecurity.version}`}
          target={selectedSecurity}
          onCancel={() => setSelectedSecurity(null)}
          onSaved={async () => {
            setSelectedSecurity(null);
            await destinations.refetch();
          }}
        />
      )}
      {selectedConnector && (
        <DestinationConnectorForm
          key={`conn-${selectedConnector.id}-v${selectedConnector.version}`}
          target={selectedConnector}
          onCancel={() => setSelectedConnector(null)}
          onSaved={async () => {
            setSelectedConnector(null);
            await destinations.refetch();
          }}
        />
      )}
      {selectedProof && (
        <form className="decision stack" onSubmit={proof}>
          <h3>
            {t("proof")}: {selectedProof.name}
          </h3>
          <p className="muted-note">{t("evidenceHelp")}</p>
          <Field label="proofRef">
            <input name="proof" required maxLength={200} />
          </Field>
          <Field label="supported">
            <input name="supported" type="checkbox" />
          </Field>
          <Field label="dedupe">
            <input
              name="days"
              type="number"
              min={7}
              max={365}
              defaultValue={7}
              required
            />
          </Field>
          <div className="actions">
            <button className="primary">{t("confirm")}</button>
            <button type="button" onClick={() => setSelectedProof(null)}>
              {t("cancel")}
            </button>
          </div>
        </form>
      )}
    </Panel>
  );
}
