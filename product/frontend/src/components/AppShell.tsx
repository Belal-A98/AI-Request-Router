import type { ReactNode } from "react";
import { useLocale } from "../i18n";
import { Alert } from "./common";
import { StatusBadge } from "./StatusBadge";

export const reviewerLinks = [
  ["/overview", "overview"],
  ["/requests", "requests"],
  ["/demo", "demo"],
  ["/developers", "developers"],
  ["/account", "account"],
] as const;

export const adminLinks = [
  ["/admin/failures", "failures"],
  ["/admin/users", "users"],
  ["/admin/sources", "sources"],
  ["/admin/destinations", "destinations"],
  ["/admin/deliveries", "deliveries"],
  ["/admin/jobs", "jobs"],
  ["/admin/audit", "audit"],
  ["/admin/health", "health"],
  ["/admin/categories", "categories"],
  ["/admin/settings", "settings"],
  ["/admin/providers", "providerProfiles"],
  ["/admin/automation", "reviewPolicies"],
] as const;

function NavIcon({ routeKey }: { routeKey: string }) {
  const paths: Record<string, string> = {
    overview: "M3 13h8V3H3v10zm10 8h8v-6h-8v6zm0-18v10h8V3h-8zM3 21h8v-4H3v4z",
    requests: "M4 5h16v12H5.17L4 18.17V5zm3 4h10v2H7V9zm0 4h7v2H7v-2z",
    demo: "M18 2H6a2 2 0 00-2 2v16a2 2 0 002 2h12a2 2 0 002-2V4a2 2 0 00-2-2zm-1 14H7v-2h10v2zm0-4H7v-2h10v2zm0-4H7V6h10v2z",
    account:
      "M12 1L3 5v6c0 5.55 3.84 10.74 9 12 5.16-1.26 9-6.45 9-12V5l-9-4zm0 10.99h7c-.53 4.12-3.28 7.79-7 8.94V12H5V6.3l7-3.11v8.8z",
    developers:
      "M9.4 16.6L4.8 12l4.6-4.6L8 6l-6 6 6 6 1.4-1.4zm5.2 0l4.6-4.6-4.6-4.6L16 6l6 6-6 6-1.4-1.4z",
    failures: "M12 2L1 21h22L12 2zm1 14h-2v-2h2zm0-4h-2V8h2z",
    users:
      "M16 11c1.66 0 2.99-1.34 2.99-3S17.66 5 16 5s-3 1.34-3 3 1.34 3 3 3zm-8 0c1.66 0 2.99-1.34 2.99-3S9.66 5 8 5 5 6.34 5 8s1.34 3 3 3zm0 2c-2.33 0-7 1.17-7 3.5V19h14v-2.5c0-2.33-4.67-3.5-7-3.5z",
    sources: "M4 6h16v4H4V6zm0 8h16v4H4v-4zm2-6v2h2V8H6zm0 8v2h2v-2H6z",
    destinations:
      "M12 2a10 10 0 100 20 10 10 0 000-20zm-1 14.93A8.01 8.01 0 014.07 13H9v3.93zm2 0V13h4.93A8.01 8.01 0 0113 16.93zM9 11H4.07A8.01 8.01 0 019 4.07V11zm4 0V4.07A8.01 8.01 0 0117.93 11H13z",
    deliveries:
      "M20 8h-3V4H3c-1.1 0-2 .9-2 2v11h2a3 3 0 006 0h6a3 3 0 006 0h2v-5l-3-4z",
    jobs: "M12 4V1L8 5l4 4V6c3.31 0 6 2.69 6 6 0 1.01-.25 1.97-.7 2.8l1.46 1.46A7.93 7.93 0 0020 12c0-4.42-3.58-8-8-8z",
    audit:
      "M14 2H6a2 2 0 00-2 2v16a2 2 0 002 2h12a2 2 0 002-2V8l-6-6zm-1 7V3.5L18.5 9H13z",
    health:
      "M12 21.35l-1.45-1.32C5.4 15.36 2 12.28 2 8.5 2 5.42 4.42 3 7.5 3c1.74 0 3.41.81 4.5 2.09C13.09 3.81 14.76 3 16.5 3 19.58 3 22 5.42 22 8.5c0 3.78-3.4 6.86-8.55 11.54L12 21.35z",
    categories:
      "M12 2l-5.5 9h11L12 2zm0 3.84L13.93 9h-3.87L12 5.84zM17.5 13c-2.49 0-4.5 2.01-4.5 4.5s2.01 4.5 4.5 4.5 4.5-2.01 4.5-4.5-2.01-4.5-4.5-4.5zm0 7a2.5 2.5 0 010-5 2.5 2.5 0 010 5zM3 21.5h8v-8H3v8zm2-6h4v4H5v-4z",
    settings:
      "M19.14 12.94c.04-.3.06-.61.06-.94s-.02-.64-.07-.94l2.03-1.58a.5.5 0 00.12-.64l-1.92-3.32a.5.5 0 00-.6-.22l-2.39.96a7.07 7.07 0 00-1.62-.94l-.36-2.54A.5.5 0 0014.39 2h-3.84a.5.5 0 00-.49.42l-.36 2.54c-.59.24-1.13.57-1.62.94l-2.39-.96a.5.5 0 00-.6.22L3.17 8.48a.5.5 0 00.12.64l2.03 1.58c-.05.3-.08.63-.08.94s.02.64.07.94l-2.03 1.58a.5.5 0 00-.12.64l1.92 3.32c.13.22.39.31.6.22l2.39-.96c.5.38 1.03.7 1.62.94l.36 2.54c.05.24.26.42.49.42h3.84c.24 0 .44-.18.49-.42l.36-2.54c.59-.24 1.13-.56 1.62-.94l2.39.96c.22.09.47 0 .6-.22l1.92-3.32a.5.5 0 00-.12-.64l-2.01-1.58zM12 15.5a3.5 3.5 0 110-7 3.5 3.5 0 010 7z",
  };
  const d = paths[routeKey] ?? paths.overview;
  return (
    <svg
      className="nav-icon"
      viewBox="0 0 24 24"
      width="16"
      height="16"
      fill="currentColor"
      aria-hidden="true"
    >
      <path d={d} />
    </svg>
  );
}

export function AppShell({
  role,
  path,
  navigate,
  onSignOut,
  signOutPending,
  signOutError,
  children,
}: {
  role: string;
  path: string;
  navigate: (url: string) => void;
  onSignOut: () => void;
  signOutPending: boolean;
  signOutError: unknown;
  children: ReactNode;
}) {
  const { t, toggle } = useLocale();
  const isAdmin = role === "admin";

  return (
    <div className="shell">
      <a className="skip-link" href="#main-content">
        {t("skipToContent")}
      </a>
      <header className="topbar">
        <div className="brand">
          <div className="brand-mark" aria-hidden="true">
            <svg viewBox="0 0 24 24" width="22" height="22" fill="currentColor">
              <path d="M12 2L4 5v6.09c0 5.05 3.41 9.76 8 10.91 4.59-1.15 8-5.86 8-10.91V5l-8-3zm-1 14l-4-4 1.41-1.41L11 13.17l5.59-5.59L18 9l-7 7z" />
            </svg>
          </div>
          <div>
            <h1>{t("app")}</h1>
            <p>{t("subtitle")}</p>
          </div>
        </div>
        <div className="actions">
          <StatusBadge value={role} />
          <button type="button" className="header-btn" onClick={toggle}>
            {t("language")}
          </button>
          <button
            type="button"
            className="header-btn"
            onClick={onSignOut}
            disabled={signOutPending}
          >
            {t("logout")}
          </button>
        </div>
      </header>
      <div className="workspace">
        <nav aria-label={t("app")}>
          <div className="nav-group">
            <span className="nav-group-label">{t("workspaceReviewer")}</span>
            {reviewerLinks.map(([url, key]) => {
              const active = path.startsWith(url);
              return (
                <button
                  key={url}
                  type="button"
                  className={active ? "selected" : ""}
                  aria-current={active ? "page" : undefined}
                  onClick={() => navigate(url)}
                >
                  <NavIcon routeKey={key} />
                  <span>{t(key)}</span>
                </button>
              );
            })}
          </div>
          {isAdmin && (
            <div className="nav-group">
              <span className="nav-group-label">{t("workspaceAdmin")}</span>
              {adminLinks.map(([url, key]) => (
                <button
                  key={url}
                  type="button"
                  className={path.startsWith(url) ? "selected" : ""}
                  aria-current={path === url ? "page" : undefined}
                  onClick={() => navigate(url)}
                >
                  <NavIcon routeKey={key} />
                  <span>{t(key)}</span>
                </button>
              ))}
            </div>
          )}
        </nav>
        <main id="main-content" tabIndex={-1} key={path}>
          <Alert error={signOutError} />
          {children}
        </main>
      </div>
    </div>
  );
}
