import { useState, type FormEvent } from "react";
import { useQuery } from "@tanstack/react-query";
import { readJson, reconcile, type DeliveryDetail } from "../api/client";
import { Alert, Field, Loading, Panel, useAction } from "../components/common";
import { useToast } from "../components/ToastProvider";
import { useLocale } from "../i18n";

export function ReconciliationPage({
  id,
  navigate,
}: {
  id: string;
  navigate: (path: string) => void;
}) {
  const { t } = useLocale();
  const notify = useToast();
  const [decision, setDecision] = useState("confirmed_delivered");
  const [body, setBody] = useState<{
    reason: string;
    evidence: string;
    receipt: string;
  }>({ reason: "", evidence: "", receipt: "" });

  const query = useQuery({
    queryKey: ["delivery", id],
    queryFn: () =>
      readJson<DeliveryDetail>(`/api/v1/deliveries/${encodeURIComponent(id)}`),
  });

  const action = useAction(async () => {
    if (!query.data) return;
    await reconcile(id, {
      decision,
      reason: body.reason,
      evidence_ref: body.evidence,
      expected_request_version: query.data.request_version,
      expected_delivery_version: query.data.version,
      quiescence_receipt:
        decision === "confirmed_not_delivered" ? body.receipt : undefined,
    });
    notify(t("saved"));
    navigate(`/admin/deliveries/${id}`);
  });

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    action.mutate();
  }

  return (
    <Panel title="reconcile">
      <p className="muted-note">{t("evidenceHelp")}</p>
      <Alert error={query.error ?? action.error} />
      {query.isPending ? (
        <Loading />
      ) : (
        query.data && (
          <form className="stack" onSubmit={submit}>
            <Field label="status">
              <select
                value={decision}
                onChange={(e) => setDecision(e.target.value)}
              >
                <option value="confirmed_delivered">{t("delivered")}</option>
                <option value="confirmed_not_delivered">
                  {t("notDelivered")}
                </option>
                <option value="close_unresolved">{t("unresolved")}</option>
              </select>
            </Field>
            <Field label="reason">
              <textarea
                required
                minLength={8}
                maxLength={500}
                value={body.reason}
                onChange={(e) =>
                  setBody((b) => ({ ...b, reason: e.target.value }))
                }
              />
            </Field>
            <Field label="proofRef">
              <input
                required
                maxLength={200}
                value={body.evidence}
                onChange={(e) =>
                  setBody((b) => ({ ...b, evidence: e.target.value }))
                }
              />
            </Field>
            {decision === "confirmed_not_delivered" && (
              <Field label="quiescence">
                <input
                  required
                  maxLength={200}
                  value={body.receipt}
                  onChange={(e) =>
                    setBody((b) => ({ ...b, receipt: e.target.value }))
                  }
                />
              </Field>
            )}
            <div className="actions">
              <button className="primary" disabled={action.isPending}>
                {t(action.isPending ? "loading" : "submit")}
              </button>
              <button type="button" onClick={() => query.refetch()}>
                {t("refresh")}
              </button>
            </div>
          </form>
        )
      )}
    </Panel>
  );
}
