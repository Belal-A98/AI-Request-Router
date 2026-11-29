import { useEffect, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api, ApiError } from "./api/client";
import { AppShell } from "./components/AppShell";
import {
  Alert,
  Loading,
  SecurityProvider,
  useAction,
} from "./components/common";
import { ToastProvider } from "./components/ToastProvider";
import { useLocale } from "./i18n";
import { AutomationPage } from "./pages/AutomationPage";
import { ProvidersPage } from "./pages/ProvidersPage";
import { AccountPage } from "./pages/AccountPage";
import { DemoPage } from "./pages/DemoPage";
import { CategoriesPage } from "./pages/CategoriesPage";
import { DeliveryDetailPage } from "./pages/DeliveryDetailPage";
import { DestinationsPage } from "./pages/DestinationsPage";
import { DevelopersPage } from "./pages/DevelopersPage";
import { FailuresPage } from "./pages/FailuresPage";
import { JournalPage } from "./pages/JournalPage";
import { LoginPage } from "./pages/LoginPage";
import { OverviewPage } from "./pages/OverviewPage";
import { ReconciliationPage } from "./pages/ReconciliationPage";
import { RequestDetailPage } from "./pages/RequestDetailPage";
import { RequestsPage } from "./pages/RequestsPage";
import { SettingsPage } from "./pages/SettingsPage";
import { SourcesPage } from "./pages/SourcesPage";
import { SystemStatusPage } from "./pages/SystemStatusPage";
import { UsersPage } from "./pages/UsersPage";

function initialPath() {
  const aliases: Record<string, string> = {
    "/": "/overview",
    "/app": "/overview",
    "/spa": "/overview",
    "/console": "/overview",
    "/dashboard": "/overview",
    "/inbox": "/requests",
    "/failures": "/admin/failures",
  };
  return aliases[window.location.pathname] ?? window.location.pathname;
}

export function App() {
  const { t } = useLocale();
  const cache = useQueryClient();
  const [path, setPath] = useState(initialPath);

  const session = useQuery({
    queryKey: ["session"],
    retry: false,
    staleTime: 0,
    queryFn: async () => {
      try {
        return await api.context();
      } catch (e) {
        if (e instanceof ApiError && e.status === 401) return null;
        throw e;
      }
    },
  });

  useEffect(() => {
    const pop = () => setPath(initialPath());
    window.addEventListener("popstate", pop);
    return () => window.removeEventListener("popstate", pop);
  }, []);

  useEffect(() => {
    const expired = () => {
      cache.clear();
      cache.setQueryData(["session"], null);
    };
    const refresh = () => {
      cache.removeQueries({ predicate: (q) => q.queryKey[0] !== "session" });
      cache.invalidateQueries({ queryKey: ["session"] });
    };
    window.addEventListener("airr:unauthorized", expired);
    window.addEventListener("airr:session-refresh", refresh);
    return () => {
      window.removeEventListener("airr:unauthorized", expired);
      window.removeEventListener("airr:session-refresh", refresh);
    };
  }, [cache]);

  function navigate(next: string) {
    window.history.pushState({}, "", next);
    setPath(next);
    window.scrollTo(0, 0);
  }

  const signOut = useAction(async () => {
    await api.logout();
    cache.clear();
    cache.setQueryData(["session"], null);
    navigate("/login");
  });

  if (session.isPending)
    return (
      <div className="auth">
        <Loading />
      </div>
    );

  if (session.error)
    return (
      <div className="auth">
        <Alert error={session.error} />
        <button type="button" onClick={() => session.refetch()}>
          {t("refresh")}
        </button>
      </div>
    );

  if (!session.data)
    return (
      <LoginPage
        onSuccess={() => {
          cache.invalidateQueries({ queryKey: ["session"] });
          navigate("/overview");
        }}
      />
    );

  const isAdmin = session.data.role === "admin";
  const parts = path.split("/").filter(Boolean);

  let screen;
  if (path === "/requests") screen = <RequestsPage navigate={navigate} />;
  else if (parts[0] === "requests" && parts[1])
    screen = <RequestDetailPage id={parts[1]} navigate={navigate} key={path} />;
  else if (path === "/demo")
    screen = <DemoPage role={session.data.role} navigate={navigate} />;
  else if (path === "/account")
    screen = <AccountPage role={session.data.role} />;
  else if (path === "/developers")
    screen = <DevelopersPage role={session.data.role} />;
  else if (parts[0] === "admin" && !isAdmin)
    screen = <Alert error={new ApiError(403, "FORBIDDEN", undefined, "")} />;
  else if (path === "/admin/automation") screen = <AutomationPage />;
  else if (path === "/admin/providers") screen = <ProvidersPage />;
  else if (path === "/admin/users") screen = <UsersPage />;
  else if (path === "/admin/sources") screen = <SourcesPage />;
  else if (path === "/admin/destinations") screen = <DestinationsPage />;
  else if (parts[0] === "admin" && parts[1] === "deliveries" && parts[2])
    screen =
      parts[3] === "reconcile" ? (
        <ReconciliationPage id={parts[2]} navigate={navigate} />
      ) : (
        <DeliveryDetailPage id={parts[2]} navigate={navigate} />
      );
  else if (path === "/admin/deliveries")
    screen = <JournalPage kind="deliveries" navigate={navigate} />;
  else if (path === "/admin/jobs")
    screen = <JournalPage kind="jobs" navigate={navigate} />;
  else if (path === "/admin/audit")
    screen = <JournalPage kind="audit-events" navigate={navigate} />;
  else if (path === "/admin/failures")
    screen = <FailuresPage navigate={navigate} />;
  else if (path === "/admin/health" || path === "/admin/system")
    screen = <SystemStatusPage />;
  else if (path === "/admin/categories") screen = <CategoriesPage />;
  else if (path === "/admin/settings") screen = <SettingsPage />;
  else screen = <OverviewPage navigate={navigate} />;

  return (
    <ToastProvider>
      <SecurityProvider>
        <AppShell
          role={session.data.role}
          path={path}
          navigate={navigate}
          onSignOut={() => signOut.mutate()}
          signOutPending={signOut.isPending}
          signOutError={signOut.error}
        >
          {screen}
        </AppShell>
      </SecurityProvider>
    </ToastProvider>
  );
}
