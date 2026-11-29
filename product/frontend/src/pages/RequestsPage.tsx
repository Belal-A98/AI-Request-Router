import { useEffect, useState, type FormEvent } from "react";
import { useQuery } from "@tanstack/react-query";
import { api, type TriageSummary } from "../api/client";
import { Alert, Field, Panel, value } from "../components/common";
import { DataTable, type TableColumn } from "../components/DataTable";
import { PaginationBar } from "../components/PaginationBar";
import { RequestInspection } from "../components/RequestInspection";
import { StatusBadge } from "../components/StatusBadge";
import { useToast } from "../components/ToastProvider";
import { formatRelativeAge } from "../utils/time";
import { categoryLabel, useLocale } from "../i18n";

const REQUEST_STATUSES = [
  "RECEIVED",
  "PENDING_REVIEW",
  "APPROVED",
  "COMPLETED",
  "REJECTED",
  "FAILED",
  "DELIVERY_UNKNOWN",
  "NEEDS_ATTENTION",
  "CLOSED_UNRESOLVED",
] as const;

const PRIORITIES = ["low", "normal", "high"] as const;

export function RequestsPage({
  navigate,
}: {
  navigate: (path: string) => void;
}) {
  const { ar, t } = useLocale();
  const notify = useToast();
  const [filters, setFilters] = useState<
    NonNullable<Parameters<typeof api.triageRequests>[0]>
  >({ limit: 25 });
  const [cursors, setCursors] = useState<string[]>([]);
  const [splitView, setSplitView] = useState(false);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [exportError, setExportError] = useState<unknown>(null);
  const [exporting, setExporting] = useState(false);

  const options = useQuery({
    queryKey: ["review-options"],
    queryFn: api.options,
  });

  const result = useQuery({
    queryKey: ["requests", filters, cursors.at(-1)],
    queryFn: () => api.triageRequests({ ...filters, cursor: cursors.at(-1) }),
  });

  const items = result.data?.items ?? [];
  const categoryList = options.data?.categories;
  const activeSelectedId =
    selectedId && items.some((r) => r.id === selectedId)
      ? selectedId
      : (items[0]?.id ?? null);

  useEffect(() => {
    if (!splitView || items.length === 0) return;
    function onKeyDown(event: KeyboardEvent) {
      if (event.metaKey || event.ctrlKey || event.altKey) return;
      if (document.querySelector("dialog[open]")) return;
      const target = event.target as HTMLElement | null;
      if (
        target?.closest("input, textarea, select, [contenteditable='true']")
      )
        return;
      if (event.key !== "j" && event.key !== "k") return;
      event.preventDefault();
      const currentIdx = items.findIndex((item) => item.id === activeSelectedId);
      const nextIdx =
        event.key === "j"
          ? Math.min(items.length - 1, currentIdx + 1)
          : Math.max(0, currentIdx <= 0 ? 0 : currentIdx - 1);
      setSelectedId(items[nextIdx]?.id ?? null);
    }
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [splitView, items, activeSelectedId]);

  function apply(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    setFilters({
      limit: 25,
      q: value(form, "q") || undefined,
      status: value(form, "status") || undefined,
      priority: value(form, "priority") || undefined,
      category: value(form, "category") || undefined,
      source_id: value(form, "source") || undefined,
      created_from: value(form, "from")
        ? value(form, "from")
        : undefined,
      created_to: value(form, "to")
        ? value(form, "to")
        : undefined,
    });
    setCursors([]);
  }

  async function downloadCsv() {
    setExportError(null);
    setExporting(true);
    try {
      const csvText = await api.exportRequestsCsv({
        limit: 500,
        status: filters.status,
        category: filters.category,
        priority: filters.priority,
        source_id: filters.source_id,
        created_from: filters.created_from,
        created_to: filters.created_to,
        q: filters.q,
      });
      const blob = new Blob([csvText], { type: "text/csv;charset=utf-8" });
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = "airr-requests.csv";
      document.body.appendChild(link);
      link.click();
      link.remove();
      URL.revokeObjectURL(url);
      notify(t("exportedCsv"));
    } catch (e) {
      setExportError(e);
    } finally {
      setExporting(false);
    }
  }

  const columns: TableColumn<TriageSummary>[] = [
    { key: "subject", header: t("subject"), render: (r) => <strong>{r.subject}</strong> },
    {
      key: "identifier",
      header: t("identifier"),
      render: (r) => <code>{r.id.slice(0, 8)}</code>,
    },
    {
      key: "source",
      header: t("source"),
      render: (r) => r.source_id,
    },
    {
      key: "category",
      header: t("category"),
      render: (r) => categoryLabel(r.category, categoryList, ar, t),
    },
    {
      key: "priority",
      header: t("priority"),
      render: (r) => <StatusBadge value={r.priority ?? "unknown"} />,
    },
    {
      key: "status",
      header: t("status"),
      render: (r) => <StatusBadge value={r.status} />,
    },
    {
      key: "created",
      header: t("created"),
      render: (r) =>
        <time dateTime={r.created_at ?? undefined} title={formatRelativeAge(r.created_at, t("justNow"), ar).utcTitle}>{formatRelativeAge(r.created_at, t("justNow"), ar).text}</time>,
    },
    {
      key: "view",
      header: t("view"),
      render: (r) => (
        <button
          type="button"
          onClick={(event) => {
            event.stopPropagation();
            if (splitView) setSelectedId(r.id);
            else navigate(`/requests/${r.id}`);
          }}
        >
          {t("view")}
        </button>
      ),
    },
  ];

  return (
    <Panel
      title="requests"
      actions={
        <>
          <button
            type="button"
            disabled={exporting}
            onClick={downloadCsv}
          >
            {t("exportCsv")}
          </button>
          <button
            type="button"
            aria-pressed={splitView}
            onClick={() => setSplitView((v) => !v)}
          >
            {t(splitView ? "tableOnlyView" : "splitView")}
          </button>
        </>
      }
    >
      <p className="muted-note">{t("utcNotice")}</p>
      <form className="filters" onSubmit={apply}>
        <Field label="search">
          <input name="q" maxLength={100} />
        </Field>
        <Field label="status">
          <select name="status">
            <option value="">{t("all")}</option>
            {REQUEST_STATUSES.map((x) => (
              <option key={x} value={x}>
                {t(x)}
              </option>
            ))}
          </select>
        </Field>
        <Field label="category">
          <select name="category">
            <option value="">{t("all")}</option>
            {(
              categoryList ??
              (["billing", "sales", "support", "other"] as const).map((id) => ({
                id,
                name_en: t(id),
                name_ar: t(id),
              }))
            ).map((c) => (
              <option key={c.id} value={c.id}>
                {ar ? c.name_ar : c.name_en}
              </option>
            ))}
          </select>
        </Field>
        <Field label="priority">
          <select name="priority">
            <option value="">{t("all")}</option>
            {PRIORITIES.map((x) => (
              <option key={x} value={x}>
                {t(x)}
              </option>
            ))}
          </select>
        </Field>
        <Field label="source">
          <select name="source">
            <option value="">{t("all")}</option>
            {options.data?.sources.map((s) => (
              <option key={s.id} value={s.id}>
                {s.name}
              </option>
            ))}
          </select>
        </Field>
        <Field label="from">
          <input name="from" type="date" />
        </Field>
        <Field label="to">
          <input name="to" type="date" />
        </Field>
        <button className="primary">{t("refresh")}</button>
      </form>
      <Alert error={result.error ?? exportError} />
      {splitView && (
        <p className="muted-note">{t("keyboardNavHint")}</p>
      )}
      <div className={splitView ? "split-layout" : undefined}>
        <div className="split-queue">
          <DataTable
            columns={columns}
            rows={result.data?.items}
            getKey={(r) => r.id}
            loading={result.isPending}
            rowClassName={
              splitView
                ? (r) => (r.id === activeSelectedId ? "row-selected" : "")
                : undefined
            }
            onRowClick={splitView ? (r) => setSelectedId(r.id) : undefined}
          />
          <PaginationBar
            hasPrevious={cursors.length > 0}
            hasNext={Boolean(result.data?.next_cursor)}
            onPrevious={() => setCursors((c) => c.slice(0, -1))}
            onNext={() => {
              if (result.data?.next_cursor)
                setCursors((c) => [...c, result.data.next_cursor!]);
            }}
          />
        </div>
        {splitView && (
          <aside className="split-detail">
            {activeSelectedId ? (
              <RequestInspection
                key={activeSelectedId}
                id={activeSelectedId}
                onCompleted={() => result.refetch()}
                onOpenFullPage={() =>
                  navigate(`/requests/${activeSelectedId}`)
                }
              />
            ) : (
              <p className="empty-state">{t("selectRequestPrompt")}</p>
            )}
          </aside>
        )}
      </div>
    </Panel>
  );
}
