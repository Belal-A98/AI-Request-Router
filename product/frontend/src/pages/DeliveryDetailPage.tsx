import { useQuery } from "@tanstack/react-query";
import { readJson, type DeliveryDetail } from "../api/client";
import { Alert, Loading, Panel } from "../components/common";
import { DataTable, type TableColumn } from "../components/DataTable";
import { StatusBadge } from "../components/StatusBadge";
import { useLocale } from "../i18n";

export function DeliveryDetailPage({
  id,
  navigate,
}: {
  id: string;
  navigate: (path: string) => void;
}) {
  const { t } = useLocale();
  const query = useQuery({
    queryKey: ["delivery", id],
    queryFn: () =>
      readJson<DeliveryDetail>(`/api/v1/deliveries/${encodeURIComponent(id)}`),
  });

  const columns: TableColumn<{ attempt_no: number; outcome: string | null }>[] = [
    {
      key: "attempt",
      header: t("attempts"),
      render: (a) => a.attempt_no,
    },
    {
      key: "outcome",
      header: t("status"),
      render: (a) => <StatusBadge value={a.outcome ?? "unknown"} />,
    },
  ];

  return (
    <Panel
      title="deliveries"
      actions={
        <button type="button" onClick={() => query.refetch()}>
          {t("refresh")}
        </button>
      }
    >
      <Alert error={query.error} />
      {query.isPending ? (
        <Loading />
      ) : (
        query.data && (
          <>
            <div className="actions">
              <StatusBadge value={query.data.status} />
              <button
                type="button"
                onClick={() => navigate(`/requests/${query.data!.request_id}`)}
              >
                {t("requests")}
              </button>
              {["UNKNOWN", "FAILED"].includes(query.data.status) && (
                <button
                  type="button"
                  className="primary"
                  onClick={() => navigate(`/admin/deliveries/${id}/reconcile`)}
                >
                  {t("reconcile")}
                </button>
              )}
            </div>
            <p className="muted-note">{t("noGuarantee")}</p>
            <dl>
              <dt>{t("identifier")}</dt>
              <dd>
                <code>{id}</code>
              </dd>
              <dt>{t("attempts")}</dt>
              <dd>{query.data.attempts_total}</dd>
              <dt>SHA-256</dt>
              <dd>
                <code>{query.data.payload_sha256 ?? "—"}</code>
              </dd>
            </dl>
            <DataTable
              columns={columns}
              rows={query.data.attempts}
              getKey={(a) => String(a.attempt_no)}
            />
          </>
        )
      )}
    </Panel>
  );
}
