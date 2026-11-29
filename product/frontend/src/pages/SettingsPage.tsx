import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api, readJson, type Health } from "../api/client";
import { Alert, Loading, Panel } from "../components/common";
import { AIConfigForm } from "../components/settings/AIConfigSection";
import { StatusBadge } from "../components/StatusBadge";
import { useLocale } from "../i18n";

export function SettingsPage() {
  const { t } = useLocale();
  const cache = useQueryClient();

  const statusQuery = useQuery({
    queryKey: ["health"],
    queryFn: () => readJson<Health>("/api/v1/system/status"),
  });
  const aiQuery = useQuery({
    queryKey: ["ai-config"],
    queryFn: api.aiConfig,
  });

  async function refreshAll() {
    await cache.invalidateQueries({ queryKey: ["ai-config"] });
    await cache.invalidateQueries({ queryKey: ["health"] });
  }

  return (
    <>
      <Panel
        title="settings"
        actions={
          <button type="button" onClick={refreshAll}>
            {t("refresh")}
          </button>
        }
      >
        <Alert error={statusQuery.error} />
        {statusQuery.isPending ? (
          <Loading />
        ) : (
          statusQuery.data && (
            <dl>
              <dt>{t("build")}</dt>
              <dd>
                <code>{statusQuery.data.build_sha ?? t("unknown")}</code>
              </dd>
              <dt>{t("compatible")}</dt>
              <dd>
                <StatusBadge
                  value={statusQuery.data.schema_compatible ? "active" : "stale"}
                />
              </dd>
              <dt>{t("externalDelivery")}</dt>
              <dd>
                <StatusBadge
                  value={
                    statusQuery.data.flags.external_enabled
                      ? "enabled"
                      : "disabled"
                  }
                />
              </dd>
              <dt>{t("mode")}</dt>
              <dd>
                <StatusBadge
                  value={statusQuery.data.flags.llm_enabled ? "llm" : "rules"}
                />
              </dd>
            </dl>
          )
        )}
      </Panel>

      <Panel title="aiConfigTitle">
        <Alert error={aiQuery.error} />
        {aiQuery.isPending ? (
          <Loading />
        ) : (
          aiQuery.data && (
            <AIConfigForm
              key={`${aiQuery.data.source}:${aiQuery.data.version}:${aiQuery.data.updated_at ?? ""}`}
              initial={aiQuery.data}
              onSaved={refreshAll}
            />
          )
        )}
      </Panel>
    </>
  );
}
