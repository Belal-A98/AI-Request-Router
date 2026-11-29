import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "../api/client";
import { Alert, Field, Loading, useAction, useSecured } from "./common";
import { DecisionSummary } from "./automation/DecisionSummary";
import { StatusBadge } from "./StatusBadge";
import { useToast } from "./ToastProvider";
import { categoryLabel, useLocale } from "../i18n";

export function RequestInspection({
  id,
  onCompleted,
  onOpenFullPage,
}: {
  id: string;
  onCompleted: () => void;
  onOpenFullPage?: () => void;
}) {
  const { ar, t } = useLocale();
  const notify = useToast();
  const secure = useSecured();
  const session = useQuery({ queryKey: ["session"], queryFn: api.context });
  const [cancelReason, setCancelReason] = useState("");
  const [cancelError, setCancelError] = useState<unknown>(null);

  const detail = useQuery({
    queryKey: ["request", id],
    queryFn: () => api.request(id),
    refetchInterval: (query) =>
      ["RECEIVED", "APPROVED"].includes(query.state.data?.status ?? "")
        ? 1500
        : false,
  });
  const options = useQuery({
    queryKey: ["review-options"],
    queryFn: api.options,
  });

  const [destinationOverride, setDestinationOverride] = useState<
    string | undefined
  >(undefined);
  const [decision, setDecision] = useState<{
    category: string;
    priority: string;
    reason: string;
  }>({ category: "", priority: "", reason: "" });

  const categoryOptions =
    options.data?.categories ??
    (["billing", "sales", "support", "other"] as const).map((slug) => ({
      id: slug,
      name_en: t(slug),
      name_ar: t(slug),
      default_priority: "normal",
      default_destination_id: null,
    }));

  const activeCategory =
    decision.category ||
    (detail.data?.category &&
    categoryOptions.some((c) => c.id === detail.data?.category)
      ? detail.data.category
      : categoryOptions[0]?.id) ||
    "other";

  const matchedCategory = options.data?.categories.find(
    (c) => c.id === activeCategory,
  );
  const suggestedDestination =
    matchedCategory?.default_destination_id &&
    options.data?.destinations.some(
      (d) => d.id === matchedCategory.default_destination_id,
    )
      ? matchedCategory.default_destination_id
      : "";
  const destinationId =
    destinationOverride !== undefined
      ? destinationOverride
      : suggestedDestination;

  const selected = options.data?.destinations.find(
    (d) => d.id === destinationId,
  );

  const approve = useAction(async () => {
    if (!detail.data) return;
    await api.approve(id, {
      expected_version: detail.data.version,
      category: activeCategory,
      priority: decision.priority || detail.data.priority || "normal",
      destination_id: selected?.id,
      destination_revision: selected?.revision,
    });
    notify(t("saved"));
    onCompleted();
  });

  const reject = useAction(async () => {
    if (!detail.data) return;
    await api.reject(id, {
      expected_version: detail.data.version,
      reason: decision.reason,
    });
    notify(t("saved"));
    onCompleted();
  });

  if (detail.isPending) return <Loading />;
  if (!detail.data) return <Alert error={detail.error} />;

  const r = detail.data;

  return (
    <div className="inspection-body">
      <div className="actions detail-meta">
        <StatusBadge value={r.status} />
        <code>{r.id}</code>
        <span className="version-pill">
          {t("version")}: {r.version}
        </span>
        <button type="button" onClick={() => detail.refetch()}>
          {t("refresh")}
        </button>
        {onOpenFullPage && (
          <button type="button" onClick={onOpenFullPage}>
            {t("openFullPage")}
          </button>
        )}
      </div>
      {r.approval_mode === "policy" && r.approved_at && (
        <p role="status">
          {t("automaticApproval")} ·{" "}
          <code>{r.approval_policy_revision?.slice(0, 8)}</code>
        </p>
      )}
      {r.automation_decisions?.[0] && (
        <section className="proposal">
          <DecisionSummary
            action={r.automation_decisions[0].action}
            reason={r.automation_decisions[0].reason}
          />
        </section>
      )}
      <h3>{t("subject")}</h3>
      <p className="detail-subject">{r.subject}</p>
      <h3>{t("message")}</h3>
      <p className="request-text">{r.message}</p>
      <h3>{t("proposals")}</h3>
      {r.classifications.map((p, i) => (
        <div className="proposal" key={i}>
          <div className="actions">
            <StatusBadge value={p.status} />
            <StatusBadge value={p.mode} />
            {p.model_version && <small>{p.model_version}</small>}
            {typeof p.confidence === "number" && (
              <small className="confidence-pill">
                {t("confidence")}: {Math.round(p.confidence * 100)}%
              </small>
            )}
          </div>
          <p className="proposal-tags">
            {categoryLabel(p.category, options.data?.categories, ar, t)} ·{" "}
            {t(p.priority ?? "unknown")}
          </p>
          <p>{p.reason ?? p.fallback_reason}</p>
        </div>
      ))}
      {r.active_delivery && (
        <section className="proposal" aria-label={t("deliveries")}>
          <h3>{t("deliveries")}</h3>
          <StatusBadge value={r.active_delivery.status} />
          {r.active_delivery.blocked_reason && (
            <p>{t(r.active_delivery.blocked_reason)}</p>
          )}
          {session.data?.role === "admin" && r.active_delivery.can_cancel && (
            <form
              className="stack"
              onSubmit={(event) => {
                event.preventDefault();
                const delivery = r.active_delivery;
                if (!delivery) return;
                setCancelError(null);
                secure(async () => {
                  try {
                    await api.cancelDelivery(delivery.id, {
                      expected_request_version: r.version,
                      expected_delivery_version: delivery.version,
                      reason: cancelReason,
                    });
                    setCancelReason("");
                    await detail.refetch();
                    notify(t("saved"));
                  } catch (error) {
                    setCancelError(error);
                    throw error;
                  }
                });
              }}
            >
              <Field label="cancelReason">
                <textarea
                  required
                  minLength={8}
                  maxLength={500}
                  value={cancelReason}
                  onChange={(e) => setCancelReason(e.target.value)}
                />
              </Field>
              <button type="submit">{t("cancelBeforeSend")}</button>
              <Alert error={cancelError} />
            </form>
          )}
        </section>
      )}
      {r.status === "PENDING_REVIEW" && (
        <section className="decision">
          <h3>{t("human")}</h3>
          <div className="filters">
            <Field label="category">
              <select
                value={activeCategory}
                onChange={(e) =>
                  setDecision((d) => ({ ...d, category: e.target.value }))
                }
              >
                {categoryOptions.map((c) => (
                  <option key={c.id} value={c.id}>
                    {ar ? c.name_ar : c.name_en}
                  </option>
                ))}
              </select>
            </Field>
            <Field label="priority">
              <select
                value={decision.priority || r.priority || "normal"}
                onChange={(e) =>
                  setDecision((d) => ({ ...d, priority: e.target.value }))
                }
              >
                {["low", "normal", "high"].map((x) => (
                  <option key={x} value={x}>
                    {t(x)}
                  </option>
                ))}
              </select>
            </Field>
            <Field label="destinations">
              <select
                value={destinationId}
                onChange={(e) => setDestinationOverride(e.target.value)}
              >
                <option value="">{t("internal")}</option>
                {options.data?.destinations.map((d) => (
                  <option key={d.id} value={d.id}>
                    {d.name}
                  </option>
                ))}
              </select>
            </Field>
          </div>
          <p className="muted-note">
            {t("shared")}:{" "}
            {selected?.payload_policy === "approved_details"
              ? Object.entries(selected.shared_fields)
                  .filter(([, v]) => v)
                  .map(([k]) => t(k))
                  .join(", ")
              : t("metadata")}
          </p>
          {selected && !selected.ready && (
            <p role="status">
              {t("destinationNotReady")}:{" "}
              {selected.blocking_reasons.map(t).join(", ")}
            </p>
          )}
          <p className="muted-note">{t("confidenceDisclaimer")}</p>
          <Alert error={options.error ?? approve.error ?? reject.error} />
          <div className="actions">
            <button
              type="button"
              className="primary"
              disabled={
                approve.isPending ||
                reject.isPending ||
                !options.data ||
                Boolean(selected && !selected.ready)
              }
              onClick={() => {
                if (window.confirm(t("approvalConfirm"))) approve.mutate();
              }}
            >
              {t("approve")}
            </button>
          </div>
          <form
            className="reject-form"
            onSubmit={(e) => {
              e.preventDefault();
              if (window.confirm(t("approvalConfirm"))) reject.mutate();
            }}
          >
            <Field label="reason">
              <textarea
                required
                minLength={3}
                maxLength={255}
                value={decision.reason}
                onChange={(e) =>
                  setDecision((d) => ({ ...d, reason: e.target.value }))
                }
              />
            </Field>
            <button
              className="danger"
              disabled={approve.isPending || reject.isPending}
            >
              {t("reject")}
            </button>
          </form>
        </section>
      )}
    </div>
  );
}
