import { useState, type FormEvent } from "react";
import { api } from "../api/client";
import { Alert, Field, value } from "../components/common";
import { useLocale } from "../i18n";

export function LoginPage({ onSuccess }: { onSuccess: () => void }) {
  const { t, toggle } = useLocale();
  const [error, setError] = useState<unknown>(null);
  const [pending, setPending] = useState(false);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    setPending(true);
    setError(null);
    try {
      await api.login(value(form, "email"), value(form, "password"));
      form.reset();
      onSuccess();
    } catch (e) {
      setError(e);
    } finally {
      setPending(false);
    }
  }

  return (
    <main className="auth">
      <section className="login panel">
        <div className="actions login-header">
          <div className="brand-inline">
            <div className="brand-mark brand-mark-dark" aria-hidden="true">
              <svg viewBox="0 0 24 24" width="20" height="20" fill="currentColor">
                <path d="M12 2L4 5v6.09c0 5.05 3.41 9.76 8 10.91 4.59-1.15 8-5.86 8-10.91V5l-8-3zm-1 14l-4-4 1.41-1.41L11 13.17l5.59-5.59L18 9l-7 7z" />
              </svg>
            </div>
            <h1>{t("app")}</h1>
          </div>
          <button type="button" onClick={toggle}>
            {t("language")}
          </button>
        </div>
        <p className="subtitle">{t("subtitle")}</p>
        <form className="stack" onSubmit={submit}>
          <Field label="email">
            <input name="email" type="email" required autoComplete="username" />
          </Field>
          <Field label="password">
            <input
              name="password"
              type="password"
              required
              autoComplete="current-password"
              minLength={12}
              maxLength={128}
            />
          </Field>
          <Alert error={error} />
          <button className="primary" disabled={pending}>
            {t(pending ? "loading" : "login")}
          </button>
        </form>
      </section>
    </main>
  );
}
