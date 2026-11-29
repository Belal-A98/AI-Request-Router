export function formatRelativeAge(
  iso: string | null | undefined,
  justNowLabel: string,
  ar: boolean,
): { text: string; utcTitle: string } {
  if (!iso) return { text: "—", utcTitle: "" };
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return { text: "—", utcTitle: iso };
  const utcTitle = date.toISOString().replace(".000Z", "Z");
  const diffSec = Math.max(0, Math.floor((Date.now() - date.getTime()) / 1000));
  if (diffSec < 60) return { text: justNowLabel, utcTitle };
  const mins = Math.floor(diffSec / 60);
  if (mins < 60) return { text: ar ? `منذ ${mins} د` : `${mins}m`, utcTitle };
  const hrs = Math.floor(mins / 60);
  if (hrs < 24) return { text: ar ? `منذ ${hrs} س` : `${hrs}h`, utcTitle };
  const days = Math.floor(hrs / 24);
  return { text: ar ? `منذ ${days} ي` : `${days}d`, utcTitle };
}
