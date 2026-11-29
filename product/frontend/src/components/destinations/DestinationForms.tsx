import { useState, type FormEvent } from "react";
import { api, type Destination } from "../../api/client";
import { Alert, Field, useSecured } from "../common";
import { useToast } from "../ToastProvider";
import { useLocale } from "../../i18n";
export interface DestinationConnectorDraft { connectorType: "webhook"; url: string; }
export const EMPTY_DESTINATION_DRAFT: DestinationConnectorDraft = { connectorType: "webhook", url: "" };
export function buildDestinationConnectorConfig(_draft: DestinationConnectorDraft) { return undefined; }
export function DestinationConnectorFields({draft, onChange}: {draft: DestinationConnectorDraft; onChange: (patch: Partial<DestinationConnectorDraft>) => void}) {
  return <Field label="url"><input name="url" type="url" required maxLength={2048} value={draft.url} onChange={e => onChange({url: e.target.value})}/></Field>;
}
export function DestinationSecurityForm({
  target,
  onCancel,
  onSaved,
}: {
  target: Destination;
  onCancel: () => void;
  onSaved: () => Promise<void>;
}) {
  const { t } = useLocale();
  const secure = useSecured();
  const notify = useToast();

  const [secretRef, setSecretRef] = useState(target.signing_key_id ?? "");
  const [signingSecret, setSigningSecret] = useState("");
  const [clearSecret, setClearSecret] = useState(false);
  const [hostApproved, setHostApproved] = useState(
    target.host_approved ?? false,
  );
  const [error, setError] = useState<unknown>(null);
  const [saving, setSaving] = useState(false);

  function saveSecurity(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError(null);
    const cleanedSecret = signingSecret.trim();
    secure(async () => {
      setSaving(true);
      try {
        await api.updateDestinationSecurity(target.id, {
          expected_version: target.version,
          secret_ref: secretRef.trim() || null,
          signing_secret: cleanedSecret || undefined,
          clear_signing_secret: clearSecret,
          host_approved: hostApproved,
        });
        await onSaved();
        notify(t("saved"));
      } catch (err) {
        setError(err);
        throw err;
      } finally {
        setSaving(false);
      }
    });
  }

  return (
    <form className="decision stack" onSubmit={saveSecurity}>
      <h3>
        {t("securitySettings")}: {target.name}
      </h3>
      <p className="muted-note">{t("revisionBumpNote")}</p>
      <div className="filters">
        <Field label="secretRef">
          <input
            value={secretRef}
            onChange={(e) => setSecretRef(e.target.value)}
            maxLength={80}
          />
        </Field>
        <Field label="signingSecret">
          <input
            type="password"
            autoComplete="new-password"
            value={signingSecret}
            minLength={32}
            maxLength={512}
            disabled={clearSecret}
            placeholder={
              target.signing_configured ? t("signingSecretHint") : ""
            }
            onChange={(e) => setSigningSecret(e.target.value)}
          />
        </Field>
        <Field label="hostApproved">
          <input
            type="checkbox"
            checked={hostApproved}
            onChange={(e) => setHostApproved(e.target.checked)}
          />
        </Field>
        {target.signing_configured && (
          <Field label="clearSigningSecret">
            <input
              type="checkbox"
              checked={clearSecret}
              onChange={(e) => setClearSecret(e.target.checked)}
            />
          </Field>
        )}
      </div>
      <Alert error={error} />
      <div className="actions">
        <button className="primary" disabled={saving}>
          {t(saving ? "loading" : "saveChanges")}
        </button>
        <button type="button" onClick={onCancel} disabled={saving}>
          {t("cancel")}
        </button>
      </div>
    </form>
  );
}

export function DestinationConnectorForm({target, onCancel, onSaved}: {target: Destination; onCancel: () => void; onSaved: () => Promise<void>}) {
  const { t } = useLocale(); const secure = useSecured(); const notify = useToast();
  const [url,setUrl] = useState(target.url); const [error,setError] = useState<unknown>(null); const [saving,setSaving] = useState(false);
  function save(event: FormEvent<HTMLFormElement>) {event.preventDefault();setError(null);secure(async()=>{setSaving(true);try {
    await api.updateDestinationConnector(target.id,{expected_version:target.version,connector_type:"webhook",url:url.trim()});await onSaved();notify(t("saved"));
  }catch(error){setError(error);throw error;}finally{setSaving(false);}});}
  return <form className="decision stack" onSubmit={save}><h3>{t("connectorSettings")}: {target.name}</h3><p className="muted-note">{t("revisionBumpNote")}</p>
    <Field label="url"><input type="url" required maxLength={2048} value={url} onChange={e=>setUrl(e.target.value)}/></Field><Alert error={error}/>
    <div className="actions"><button className="primary" disabled={saving}>{t("saveChanges")}</button><button type="button" onClick={onCancel} disabled={saving}>{t("cancel")}</button></div>
  </form>;
}
