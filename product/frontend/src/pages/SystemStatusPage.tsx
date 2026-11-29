import { useQuery } from "@tanstack/react-query";
import { readJson, type Health } from "../api/client";
import { Alert, Loading, Panel } from "../components/common";
import { StatusBadge } from "../components/StatusBadge";
import { useLocale } from "../i18n";

export function SystemStatusPage({ settings = false }: { settings?: boolean }) {
  const { t } = useLocale();
  const query = useQuery({
    queryKey: ["health"],
    queryFn: () => readJson<Health>("/api/v1/system/status"),
  });

  return (
    <Panel
      title={settings ? "settings" : "health"}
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
            <p className="muted-note">{t("setup")}</p>
            <dl>
              <dt>{t("build")}</dt>
              <dd>
                <code>{query.data.build_sha ?? t("unknown")}</code>
              </dd>
              <dt>{t("compatible")}</dt>
              <dd>
                <StatusBadge
                  value={query.data.schema_compatible ? "active" : "stale"}
                />
              </dd>
              <dt>{t("backup")}</dt>
              <dd>
                {query.data.backup.status === "RESTORE_VERIFIED"
                  ? query.data.backup.last_verified_at
                  : t("unknown")}
              </dd>
              <dt>{t("retention")}</dt><dd><StatusBadge value={query.data.retention_policy_status} /></dd>
              <dt>{t("mode")}</dt>
              <dd>
                <StatusBadge
                  value={query.data.flags.llm_enabled ? "llm" : "rules"}
                />
              </dd>
            </dl>
            <p className="muted-note">{t("historicalWorkers")}: {query.data.workers.filter((w) => w.stale).length}</p>
            <div className="worker-grid">
              {query.data.workers.filter((w) => !w.stale).map((w, i) => (
                <div className="worker-card" key={i}>
                  <div className="actions">
                    <strong>{t(w.type)}</strong>
                    <StatusBadge value={w.stale ? "stale" : "active"} />
                  </div>
                  <small>{new Date(w.last_seen_at).toISOString()}</small>
                </div>
              ))}
            </div>
          </>
        )
      )}
    </Panel>
  );
}
