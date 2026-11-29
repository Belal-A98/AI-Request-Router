import { statusToneClass } from "./StatusBadge";

export function MetricCard({
  label,
  value,
  statusKey,
  sharePercent,
}: {
  label: string;
  value: number | string;
  statusKey?: string;
  sharePercent?: number;
}) {
  const tone = statusKey ? statusToneClass(statusKey) : "tone-info";
  return (
    <article className={`metric ${tone}`}>
      <div className="metric-head">
        <span>{label}</span>
        {typeof sharePercent === "number" && (
          <small className="metric-pct">{sharePercent}%</small>
        )}
      </div>
      <strong>{value}</strong>
      {typeof sharePercent === "number" && (
        <div className="metric-bar-track" aria-hidden="true">
          <div
            className="metric-bar-fill"
            style={{ width: `${Math.min(100, Math.max(0, sharePercent))}%` }}
          />
        </div>
      )}
    </article>
  );
}
