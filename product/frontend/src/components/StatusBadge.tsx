import { useLocale } from "../i18n";

const TONE_BY_VALUE: Record<string, string> = {
  COMPLETED: "tone-success",
  DONE: "tone-success",
  SENT: "tone-success",
  VALID: "tone-success",
  enabled: "tone-success",
  active: "tone-success",
  RESTORE_VERIFIED: "tone-success",
  delivered: "tone-success",
  CONFIGURED: "tone-success",
  approved: "tone-success",

  PENDING_REVIEW: "tone-warning",
  RETRY_WAITING: "tone-warning",
  CLAIMED: "tone-warning",
  PENDING: "tone-warning",
  stale: "tone-warning",
  unapproved: "tone-warning",
  notReady: "tone-warning",
  normal: "tone-neutral",
  CANCELLED: "tone-neutral",

  ready: "tone-success",
  FAILED: "tone-danger",
  REJECTED: "tone-danger",
  INVALID: "tone-danger",
  DELIVERY_UNKNOWN: "tone-danger",
  UNKNOWN: "tone-danger",
  NEEDS_ATTENTION: "tone-danger",
  CLOSED_UNRESOLVED: "tone-danger",
  disabled: "tone-neutral",
  high: "tone-danger",
  notDelivered: "tone-danger",

  APPROVED: "tone-info",
  RECEIVED: "tone-info",
  admin: "tone-info",
  llm: "tone-info",
  hybrid: "tone-info",
  slack: "tone-info",
  teams: "tone-info",
  email_smtp: "tone-info",
  webhook: "tone-neutral",
  api_webhook: "tone-neutral",
  mapped_webhook: "tone-info",
  email_imap: "tone-info",
};

export function statusToneClass(value: string): string {
  return TONE_BY_VALUE[value] ?? "tone-neutral";
}

export function StatusBadge({
  value,
  raw = false,
}: {
  value: string;
  raw?: boolean;
}) {
  const { t } = useLocale();
  const tone = statusToneClass(value);
  return <span className={`badge ${tone}`}>{raw ? value : t(value)}</span>;
}
