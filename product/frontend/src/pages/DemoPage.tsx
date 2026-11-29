import { useQuery } from "@tanstack/react-query";
import { api } from "../api/client";
import { Alert, Loading, Panel } from "../components/common";
import { MetricCard } from "../components/MetricCard";
import { StatusBadge } from "../components/StatusBadge";
import { useLocale } from "../i18n";

export function DemoPage({
  role,
  navigate,
}: {
  role: string;
  navigate: (path: string) => void;
}) {
  const { t } = useLocale();
  const overview = useQuery({
    queryKey: ["overview", "demo"],
    queryFn: () => api.overview(),
  });
  const counts = overview.data?.counts_by_status ?? {};

  return (
    <Panel
      title="demo"
      actions={
        <div className="actions">
          <button type="button" onClick={() => overview.refetch()}>
            {t("refresh")}
          </button>
          <StatusBadge value={role} />
        </div>
      }
    >
      <p>{t("demoIntro")}</p>
      <p className="muted-note">{t("guide")}</p>
      <div className="utc-banner">
        <span>{t("utcNotice")}</span>
        <div className="actions">
          <button
            type="button"
            className="primary"
            onClick={() => navigate("/requests")}
          >
            {t("demoGotoQueue")}
          </button>
          <button type="button" onClick={() => navigate("/overview")}>
            {t("demoGotoOverview")}
          </button>
          <button type="button" onClick={() => navigate("/developers")}>
            {t("demoGotoDev")}
          </button>
        </div>
      </div>

      <Alert error={overview.error} />
      {overview.isPending ? (
        <Loading />
      ) : (
        <div className="metrics">
          <MetricCard label={t("total")} value={overview.data?.total ?? 0} />
          <MetricCard
            label={t("PENDING_REVIEW")}
            value={counts.pending_review ?? 0}
            statusKey="PENDING_REVIEW"
          />
          <MetricCard
            label={t("COMPLETED")}
            value={counts.completed ?? 0}
            statusKey="COMPLETED"
          />
          <MetricCard
            label={t("NEEDS_ATTENTION")}
            value={counts.needs_attention ?? 0}
            statusKey="NEEDS_ATTENTION"
          />
        </div>
      )}

      <h3>{t("demoWorkflowTitle")}</h3>
      <div className="demo-grid">
        <article className="demo-step-card">
          <strong>{t("demoStep1Title")}</strong>
          <p className="muted-note">{t("demoStep1Body")}</p>
        </article>
        <article className="demo-step-card">
          <strong>{t("demoStep2Title")}</strong>
          <p className="muted-note">{t("demoStep2Body")}</p>
        </article>
        <article className="demo-step-card">
          <strong>{t("demoStep3Title")}</strong>
          <p className="muted-note">{t("demoStep3Body")}</p>
        </article>
        <article className="demo-step-card">
          <strong>{t("demoStep4Title")}</strong>
          <p className="muted-note">{t("demoStep4Body")}</p>
        </article>
      </div>
    </Panel>
  );
}
