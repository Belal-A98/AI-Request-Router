import { useState, type FormEvent } from "react";
import { api, type Source, type SourceConnectorType } from "../../api/client";
import { Alert, Field, useSecured } from "../common";
import { useToast } from "../ToastProvider";
import { useLocale } from "../../i18n";

export interface SourceConnectorDraft {
  connectorType: SourceConnectorType;
  mapExternalId: string;
  mapSubject: string;
  mapMessage: string;
}
export const EMPTY_SOURCE_CONNECTOR_DRAFT: SourceConnectorDraft = {
  connectorType: "api_webhook", mapExternalId: "", mapSubject: "", mapMessage: "",
};
export function buildSourceConnectorPayloads(draft: SourceConnectorDraft) {
  return { connector_type: draft.connectorType, field_mapping: draft.connectorType === "mapped_webhook" ? {
    external_id: draft.mapExternalId.trim() || undefined,
    subject: draft.mapSubject.trim() || undefined,
    message: draft.mapMessage.trim() || undefined,
  } : undefined };
}
export function SourceConnectorFields({ draft, onChange }: {
  draft: SourceConnectorDraft; onChange: (patch: Partial<SourceConnectorDraft>) => void;
}) {
  const { t } = useLocale();
  return <>
    <Field label="connectorType"><select value={draft.connectorType} onChange={e => onChange({ connectorType: e.target.value === "mapped_webhook" ? "mapped_webhook" : "api_webhook" })}>
      <option value="api_webhook">{t("api_webhook")}</option><option value="mapped_webhook">{t("mapped_webhook")}</option>
    </select></Field>
    {draft.connectorType === "mapped_webhook" && (["mapExternalId", "mapSubject", "mapMessage"] as const).map(key =>
      <Field key={key} label={key}><input maxLength={155} value={draft[key]} onChange={e => onChange({ [key]: e.target.value })} /></Field>
    )}
  </>;
}
export function SourceConnectorForm({ target, onCancel, onSaved }: {target: Source; onCancel: () => void; onSaved: () => Promise<void>}) {
  const { t } = useLocale(); const secure = useSecured(); const notify = useToast();
  const [error, setError] = useState<unknown>(null); const [saving, setSaving] = useState(false);
  const [draft, setDraft] = useState<SourceConnectorDraft>({connectorType: target.connector_type ?? "api_webhook", mapExternalId: target.field_mapping?.external_id ?? "", mapSubject: target.field_mapping?.subject ?? "", mapMessage: target.field_mapping?.message ?? ""});
  function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault(); setError(null);
    secure(async () => { setSaving(true); try {
      await api.updateSourceConnector(target.id, {expected_version: target.version, ...buildSourceConnectorPayloads(draft)});
      await onSaved(); notify(t("saved"));
    } catch (error) {setError(error); throw error;} finally {setSaving(false);} });
  }
  return <form className="decision stack" onSubmit={save}><h3>{t("connectorSettings")}: {target.name}</h3>
    <div className="filters"><SourceConnectorFields draft={draft} onChange={patch => setDraft(old => ({...old, ...patch}))}/></div>
    <Alert error={error}/><div className="actions"><button className="primary" disabled={saving}>{t("saveChanges")}</button><button type="button" onClick={onCancel} disabled={saving}>{t("cancel")}</button></div>
  </form>;
}
