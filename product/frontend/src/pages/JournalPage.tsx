import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { readJson, type JournalRow } from "../api/client";
import { Alert, Field, Panel } from "../components/common";
import { DataTable, type TableColumn } from "../components/DataTable";
import { PaginationBar } from "../components/PaginationBar";
import { StatusBadge } from "../components/StatusBadge";
import { useLocale } from "../i18n";

export function JournalPage({
  kind,
  navigate,
}: {
  kind: "deliveries" | "jobs" | "audit-events";
  navigate: (path: string) => void;
}) {
  const { t } = useLocale();
  const [status, setStatus] = useState("");
  const [offset, setOffset] = useState(0);

  const query = useQuery({
    queryKey: [kind, status, offset],
    queryFn: () =>
      readJson<{ items: JournalRow[] }>(
        `/api/v1/${kind}?limit=50&offset=${offset}${status ? `&status=${encodeURIComponent(status)}` : ""}`,
      ),
  });

  const columns: TableColumn<JournalRow>[] = [
    {
      key: "identifier",
      header: t("identifier"),
      render: (r) => <code>{r.id.slice(0, 8)}</code>,
    },
    {
      key: "status",
      header: t("status"),
      render: (r) => <StatusBadge value={r.status ?? r.event_type ?? "unknown"} />,
    },
    {
      key: "attempts",
      header: t("attempts"),
      render: (r) => r.attempts_total ?? r.attempts ?? "—",
    },
    {
      key: "reason",
      header: t("reason"),
      render: (r) => r.last_error_code ?? r.blocked_reason ?? r.actor_type ?? "—",
    },
    {
      key: "view",
      header: t("view"),
      render: (r) =>
        kind === "deliveries" ? (
          <button
            type="button"
            onClick={() => navigate(`/admin/deliveries/${r.id}`)}
          >
            {t("view")}
          </button>
        ) : (
          r.request_id && (
            <button
              type="button"
              onClick={() => navigate(`/requests/${r.request_id}`)}
            >
              {t("view")}
            </button>
          )
        ),
    },
  ];

  const statusOptions = [
    "PENDING",
    "CLAIMED",
    "FAILED",
    ...(kind === "jobs" ? ["DONE"] : ["SENT", "UNKNOWN", "RETRY_WAITING"]),
  ];

  return (
    <Panel
      title={kind === "audit-events" ? "audit" : kind}
      actions={
        <button type="button" onClick={() => query.refetch()}>
          {t("refresh")}
        </button>
      }
    >
      {kind !== "audit-events" && (
        <div className="filters">
          <Field label="status">
            <select
              value={status}
              onChange={(e) => {
                setStatus(e.target.value);
                setOffset(0);
              }}
            >
              <option value="">{t("all")}</option>
              {statusOptions.map((s) => (
                <option key={s} value={s}>
                  {t(s)}
                </option>
              ))}
            </select>
          </Field>
        </div>
      )}
      <Alert error={query.error} />
      <DataTable
        columns={columns}
        rows={query.data?.items}
        getKey={(r) => r.id}
        loading={query.isPending}
      />
      <PaginationBar
        hasPrevious={offset > 0}
        hasNext={(query.data?.items.length ?? 0) >= 50}
        onPrevious={() => setOffset((o) => Math.max(0, o - 50))}
        onNext={() => setOffset((o) => o + 50)}
      />
    </Panel>
  );
}
