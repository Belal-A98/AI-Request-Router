import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api, retryClassification } from "../api/client";
import { Alert, Field, Panel } from "../components/common";
import { useToast } from "../components/ToastProvider";
import { useLocale } from "../i18n";
import { JournalPage } from "./JournalPage";

export function FailuresPage({
  navigate,
}: {
  navigate: (path: string) => void;
}) {
  const { t } = useLocale();
  const notify = useToast();
  const cache = useQueryClient();
  const query = useQuery({
    queryKey: ["failures"],
    queryFn: () => api.requests({ status: "FAILED", limit: 100 }),
  });
  const [reason, setReason] = useState("");
  const [error, setError] = useState<unknown>(null);

  async function retry(id: string) {
    try {
      const request = await api.request(id);
      await retryClassification(id, request.version, reason);
      await cache.invalidateQueries();
      notify(t("saved"));
    } catch (e) {
      setError(e);
    }
  }

  return (
    <>
      <Panel title="failures">
        <p className="muted-note">{t("evidenceHelp")}</p>
        <Field label="reason">
          <input
            minLength={8}
            maxLength={500}
            value={reason}
            onChange={(e) => setReason(e.target.value)}
          />
        </Field>
        <Alert error={error ?? query.error} />
        <div className="failure-list">
          {query.data?.items.map((r) => (
            <div className="actions failure-row" key={r.id}>
              <code>{r.id.slice(0, 8)}</code>
              <button
                type="button"
                onClick={() => navigate(`/requests/${r.id}`)}
              >
                {t("view")}
              </button>
              <button
                type="button"
                disabled={reason.trim().length < 8}
                onClick={() => retry(r.id)}
              >
                {t("retry")}
              </button>
            </div>
          ))}
        </div>
      </Panel>
      <JournalPage kind="deliveries" navigate={navigate} />
    </>
  );
}
