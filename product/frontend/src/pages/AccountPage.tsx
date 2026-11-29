import { useState, type FormEvent } from "react";
import { api } from "../api/client";
import { Alert, Field, Panel } from "../components/common";
import { StatusBadge } from "../components/StatusBadge";
import { useToast } from "../components/ToastProvider";
import { useLocale } from "../i18n";

export function AccountPage({ role }: { role: string }) {
  const { t } = useLocale();
  const notify = useToast();
  const [currentPassword, setCurrentPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [done, setDone] = useState(false);

  async function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError(null);
    setDone(false);
    setSaving(true);
    try {
      await api.changePassword({
        current_password: currentPassword,
        new_password: newPassword,
      });
      setCurrentPassword("");
      setNewPassword("");
      setDone(true);
      notify(t("passwordChanged"));
    } catch (err) {
      setError(err);
    } finally {
      setSaving(false);
    }
  }

  return (
    <Panel title="account" actions={<StatusBadge value={role} />}>
      <form className="stack" onSubmit={onSubmit}>
        <div className="filters">
          <Field label="currentPassword">
            <input
              name="current_password"
              type="password"
              autoComplete="current-password"
              required
              minLength={1}
              maxLength={128}
              value={currentPassword}
              onChange={(e) => setCurrentPassword(e.target.value)}
            />
          </Field>
          <Field label="newPassword">
            <input
              name="new_password"
              type="password"
              autoComplete="new-password"
              required
              minLength={12}
              maxLength={128}
              value={newPassword}
              onChange={(e) => setNewPassword(e.target.value)}
            />
          </Field>
        </div>
        <Alert error={error} />
        {done && (
          <div role="status" className="proposal">
            {t("passwordChanged")}
          </div>
        )}
        <div className="actions">
          <button className="primary" type="submit" disabled={saving}>
            {t(saving ? "loading" : "changePassword")}
          </button>
        </div>
      </form>
    </Panel>
  );
}
