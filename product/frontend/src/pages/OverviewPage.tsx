import type { ReactNode } from "react";
import { useQuery } from "@tanstack/react-query";
import { api, type DailyMetricPoint } from "../api/client";
import { Alert, Loading, Panel } from "../components/common";
import { MetricCard } from "../components/MetricCard";
import { StatusBadge, statusToneClass } from "../components/StatusBadge";
import { useLocale } from "../i18n";

function formatDuration(seconds: number | null | undefined): string {
  if (seconds === null || seconds === undefined) return "—";
  if (seconds < 60) return `${Math.round(seconds)}s`;
  if (seconds < 3600) return `${(seconds / 60).toFixed(1)}m`;
  return `${(seconds / 3600).toFixed(1)}h`;
}

function DailyVolumeChart({
  points,
  title,
  emptyLabel,
}: {
  points: DailyMetricPoint[];
  title: string;
  emptyLabel: string;
}) {
  if (points.length === 0) {
    return <p className="empty-state">{emptyLabel}</p>;
  }
  const maxVal = Math.max(1, ...points.map((p) => p.total));
  const width = 560;
  const height = 160;
  const chartHeight = 115;
  const slotWidth = width / points.length;
  const barWidth = Math.min(36, Math.max(12, slotWidth * 0.56));

  return (
    <svg
      className="volume-chart"
      viewBox={`0 0 ${width} ${height}`}
      role="img"
      aria-label={title}
    >
      {points.map((point, idx) => {
        const x = idx * slotWidth + (slotWidth - barWidth) / 2;
        const barH = (point.total / maxVal) * chartHeight;
        const y = chartHeight - barH + 14;
        const compH = (point.completed / maxVal) * chartHeight;
        const compY = chartHeight - compH + 14;
        return (
          <g key={point.day}>
            <title>
              {point.day}: {point.total}
            </title>
            <rect
              x={x}
              y={y}
              width={barWidth}
              height={Math.max(2, barH)}
              rx={4}
              className="chart-bar-total"
            />
            {point.completed > 0 && (
              <rect
                x={x}
                y={compY}
                width={barWidth}
                height={Math.max(2, compH)}
                rx={4}
                className="chart-bar-completed"
              />
            )}
            <text
              x={x + barWidth / 2}
              y={y - 4}
              textAnchor="middle"
              className="chart-value"
            >
              {point.total}
            </text>
            <text
              x={x + barWidth / 2}
              y={height - 6}
              textAnchor="middle"
              className="chart-axis"
            >
              {point.day.slice(5)}
            </text>
          </g>
        );
      })}
    </svg>
  );
}

function BreakdownBars({
  title,
  entries,
  total,
  renderLabel,
}: {
  title: string;
  entries: [string, number][];
  total: number;
  renderLabel: (key: string) => ReactNode;
}) {
  return (
    <div className="distribution-card">
      <div className="distribution-header">
        <span>{title}</span>
        <small>{total}</small>
      </div>
      {entries.length === 0 ? (
        <p className="empty-state">—</p>
      ) : (
        <div className="breakdown-list">
          {entries.map(([key, count]) => {
            const pct = total > 0 ? Math.round((count / total) * 100) : 0;
            return (
              <div className="bar-row" key={key}>
                <span className="bar-label">{renderLabel(key)}</span>
                <div className="bar-track" aria-hidden="true">
                  <div className="bar-fill" style={{ width: `${pct}%` }} />
                </div>
                <small className="metric-pct">
                  {count} ({pct}%)
                </small>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}

export function OverviewPage({ navigate }: { navigate: (path: string) => void }) {
  const { t } = useLocale();
  const result = useQuery({ queryKey: ["overview"], queryFn: () => api.overview() });
  const total = result.data?.total ?? 0;
  const entries = Object.entries(result.data?.counts_by_status ?? {});
  const categoryEntries = Object.entries(
    result.data?.counts_by_category ?? {},
  );
  const priorityEntries = Object.entries(
    result.data?.counts_by_priority ?? {},
  );
  const agreementPct =
    result.data?.ai_agreement_rate !== null &&
    result.data?.ai_agreement_rate !== undefined
      ? `${Math.round(result.data.ai_agreement_rate * 100)}%`
      : "—";

  return (
    <Panel
      title="overview"
      actions={
        <button type="button" onClick={() => result.refetch()}>
          {t("refresh")}
        </button>
      }
    >
      <p className="muted-note">{t("utcNotice")}</p>
      <div className="actions"><button className="primary" type="button" onClick={() => navigate("/requests")}>{t("reviewNext")}</button><button type="button" onClick={() => navigate("/demo")}>{t("demo")}</button></div>
      <Alert error={result.error} />
      {result.isPending ? (
        <Loading />
      ) : (
        <>
          <div className="metrics">
            <MetricCard label={t("total")} value={total} />
            {[
              ["PENDING_REVIEW", result.data?.counts_by_status.pending_review ?? 0],
              ["COMPLETED", result.data?.counts_by_status.completed ?? 0],
              ["needsAction", ["failed", "needs_attention", "delivery_unknown"].reduce((sum, key) => sum + (result.data?.counts_by_status[key] ?? 0), 0)],
            ].map(([name, count]) => <MetricCard key={name} label={t(String(name))} value={Number(count)} />)}
          </div>

          <div className="analytics-kpis">
            <div className="metric">
              <div className="metric-head">
                <span>{t("aiAgreement")}</span>
              </div>
              <strong>{agreementPct}</strong>
              <small>{t("agreementSample")}: {result.data?.ai_agreement_sample_count ?? 0}</small>
            </div>
            <div className="metric">
              <div className="metric-head">
                <span>{t("avgApprovalTime")}</span>
              </div>
              <strong>{formatDuration(result.data?.avg_review_seconds)}</strong>
            </div>
          </div>

          {total > 0 && entries.length > 0 && (
            <div className="distribution-card">
              <div className="distribution-header">
                <span>{t("distribution")}</span>
                <small>{total}</small>
              </div>
              <div className="distribution-bar" aria-hidden="true">
                {entries.map(([name, count]) => {
                  const pct = (count / total) * 100;
                  if (pct <= 0) return null;
                  return (
                    <span
                      key={name}
                      className={`distribution-seg ${statusToneClass(name.toUpperCase())}`}
                      style={{ width: `${pct}%` }}
                      title={`${t(name.toUpperCase())}: ${count}`}
                    />
                  );
                })}
              </div>
            </div>
          )}

          <div className="distribution-card">
            <div className="distribution-header">
              <span>{t("dailyCohort")}</span>
              <small>{result.data?.daily_volume?.length ?? 0}</small>
            </div>
            <DailyVolumeChart
              points={result.data?.daily_volume ?? []}
              title={t("dailyCohort")}
              emptyLabel={t("noTrendData")}
            />
          </div>

          <div className="analytics-grid">
            <BreakdownBars
              title={t("byCategory")}
              entries={categoryEntries}
              total={total}
              renderLabel={(k) => t(k)}
            />
            <BreakdownBars
              title={t("byPriority")}
              entries={priorityEntries}
              total={total}
              renderLabel={(k) => <StatusBadge value={k} />}
            />
          </div>
        </>
      )}
    </Panel>
  );
}
