import {
  createContext,
  useContext,
  useEffect,
  useRef,
  useState,
  type FormEvent,
  type ReactNode,
} from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { ApiError, api } from "../api/client";
import { useLocale } from "../i18n";

export function Alert({ error }: { error: unknown }) {
  const { t } = useLocale();
  if (!error) return null;
  let key = "error";
  if (error instanceof ApiError) {
    const codeKey = error.code ? `err_${error.code}` : "";
    if (codeKey && t(codeKey) !== codeKey) {
      key = codeKey;
    } else {
      key =
        { 401: "expired", 403: "forbidden", 409: "conflict", 429: "limited" }[
          error.status
        ] ?? "error";
    }
  }
  return (
    <div role="alert" className="alert">
      {t(key)}
      {error instanceof ApiError && (error.code || error.trace) && (
        <small className="alert-meta">
          {error.code && error.code !== "HTTP_ERROR" && <code>{error.code}</code>}
          {error.code && error.code !== "HTTP_ERROR" && error.trace ? " · " : ""}
          {error.trace ?? ""}
        </small>
      )}
    </div>
  );
}

export function Loading() {
  const { t } = useLocale();
  return (
    <div className="loading-state" role="status">
      <span className="spinner" aria-hidden="true" />
      <span>{t("loading")}</span>
    </div>
  );
}

export function Field({
  label,
  children,
}: {
  label: string;
  children: ReactNode;
}) {
  const { t } = useLocale();
  return (
    <label className="field">
      <span>{t(label)}</span>
      {children}
    </label>
  );
}

export function Panel({
  title,
  actions,
  children,
}: {
  title: string;
  actions?: ReactNode;
  children: ReactNode;
}) {
  const { t } = useLocale();
  return (
    <section className="panel">
      <div className="panel-header">
        <h2>{t(title)}</h2>
        {actions && <div className="actions">{actions}</div>}
      </div>
      {children}
    </section>
  );
}

export function value(form: HTMLFormElement, name: string) {
  const item = new FormData(form).get(name);
  return typeof item === "string" ? item : "";
}

export function useAction<TArgs = void, TResult = unknown>(
  action: (args: TArgs) => Promise<TResult>,
) {
  const query = useQueryClient();
  return useMutation({
    mutationFn: action,
    retry: false,
    onSuccess: () =>
      query.invalidateQueries({
        predicate: (q) =>
          q.queryKey[0] !== "session" && q.queryKey[0] !== "review-options",
      }),
  });
}

type SecuredAction = (action: () => Promise<void>) => void;
const Security = createContext<SecuredAction>(() => {
  throw new Error("Missing security provider");
});
export const useSecured = () => useContext(Security);

export function SecurityProvider({ children }: { children: ReactNode }) {
  const { t } = useLocale();
  const dialog = useRef<HTMLDialogElement>(null);
  const openerRef = useRef<HTMLElement | null>(null);
  const reauthenticatedUntil = useRef(0);
  const [action, setAction] = useState<(() => Promise<void>) | null>(null);

  function closeDialog() {
    dialog.current?.close();
    setAction(null);
    const opener = openerRef.current;
    openerRef.current = null;
    if (opener && opener.isConnected) {
      window.setTimeout(() => opener.focus(), 0);
    }
  }

  const mutation = useMutation({
    mutationFn: async ({
      password,
      run,
    }: {
      password?: string;
      run: () => Promise<void>;
    }) => {
      if (password !== undefined) {
        await api.reauth(password);
        // UX hint only: the server independently enforces its five-minute window.
        reauthenticatedUntil.current = Date.now() + 290_000;
      }
      await run();
    },
    retry: false,
    onError: (error) => {
      if (error instanceof ApiError && [401, 403].includes(error.status))
        reauthenticatedUntil.current = 0;
    },
    onSuccess: closeDialog,
  });
  useEffect(() => {
    if (action) dialog.current?.showModal();
  }, [action]);
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const password = value(event.currentTarget, "password");
    event.currentTarget.reset();
    if (action) mutation.mutate({ password, run: action });
  }
  return (
    <Security.Provider
      value={(fn) => {
        if (mutation.isPending) return;
        mutation.reset();
        if (Date.now() < reauthenticatedUntil.current)
          mutation.mutate({ run: fn });
        else {
          openerRef.current =
            document.activeElement instanceof HTMLElement
              ? document.activeElement
              : null;
          setAction(() => fn);
        }
      }}
    >
      {children}
      {!action && <Alert error={mutation.error} />}
      <dialog
        ref={dialog}
        aria-labelledby="reauth-title"
        onCancel={(event) => {
          event.preventDefault();
          closeDialog();
        }}
      >
        <form onSubmit={submit}>
          <h2 id="reauth-title">{t("reauth")}</h2>
          <p>{t("reauthHelp")}</p>
          <Field label="password">
            <input
              name="password"
              type="password"
              autoComplete="current-password"
              required
              minLength={12}
              maxLength={128}
            />
          </Field>
          <Alert error={mutation.error} />
          <div className="actions">
            <button
              type="button"
              onClick={closeDialog}
              disabled={mutation.isPending}
            >
              {t("cancel")}
            </button>
            <button className="primary" disabled={mutation.isPending}>
              {t(mutation.isPending ? "loading" : "confirm")}
            </button>
          </div>
        </form>
      </dialog>
    </Security.Provider>
  );
}
