import { useState, type FormEvent } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  api,
  type Category,
  type Destination,
} from "../api/client";
import { Alert, Field, Panel, useSecured } from "../components/common";
import { DataTable, type TableColumn } from "../components/DataTable";
import { StatusBadge } from "../components/StatusBadge";
import { useToast } from "../components/ToastProvider";
import { useLocale } from "../i18n";

type PriorityLevel = "low" | "normal" | "high";

function toPriority(raw: string): PriorityLevel {
  return raw === "low" || raw === "high" ? raw : "normal";
}

function parseKeywords(raw: string): string[] {
  return raw
    .split(",")
    .map((item) => item.trim())
    .filter(Boolean);
}

function CategoryForm({
  initial,
  destinations,
  onCancel,
  onSaved,
}: {
  initial: Category | null;
  destinations: Destination[];
  onCancel: () => void;
  onSaved: () => Promise<void>;
}) {
  const { t } = useLocale();
  const secure = useSecured();
  const notify = useToast();

  const [slug, setSlug] = useState(initial?.id ?? "");
  const [nameEn, setNameEn] = useState(initial?.name_en ?? "");
  const [nameAr, setNameAr] = useState(initial?.name_ar ?? "");
  const [keywordsText, setKeywordsText] = useState(
    (initial?.keywords ?? []).join(", "),
  );
  const [promptInstruction, setPromptInstruction] = useState(
    initial?.prompt_instruction ?? "",
  );
  const [defaultPriority, setDefaultPriority] = useState<PriorityLevel>(
    toPriority(initial?.default_priority ?? "normal"),
  );
  const [destinationId, setDestinationId] = useState(
    initial?.default_destination_id ?? "",
  );
  const [displayOrder, setDisplayOrder] = useState(
    String(initial?.display_order ?? 100),
  );
  const [enabled, setEnabled] = useState(initial?.enabled ?? true);

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const payload = {
      name_en: nameEn.trim(),
      name_ar: nameAr.trim(),
      keywords: parseKeywords(keywordsText),
      prompt_instruction: promptInstruction.trim(),
      default_priority: defaultPriority,
      default_destination_id: destinationId || null,
      enabled: initial?.id === "other" ? true : enabled,
      display_order: Math.max(0, Math.min(10000, Number(displayOrder) || 0)),
    };

    secure(async () => {
      if (initial) {
        await api.updateCategory(initial.id, {
          ...payload,
          expected_version: initial.version,
        });
      } else {
        await api.createCategory({
          id: slug.trim().toLowerCase(),
          ...payload,
        });
      }
      await onSaved();
      notify(t("saved"));
    });
  }

  return (
    <form className={initial ? "decision stack" : "stack"} onSubmit={submit}>
      {initial && (
        <div className="actions detail-meta">
          <code>{initial.id}</code>
          <span className="version-pill">
            {t("version")}: {initial.version}
          </span>
        </div>
      )}
      <div className="filters">
        {!initial && (
          <Field label="categorySlug">
            <input
              value={slug}
              onChange={(e) => setSlug(e.target.value)}
              pattern="^[a-z][a-z0-9_-]{0,49}$"
              maxLength={50}
              placeholder="shipping"
              required
            />
          </Field>
        )}
        <Field label="nameEn">
          <input
            value={nameEn}
            onChange={(e) => setNameEn(e.target.value)}
            maxLength={80}
            required
          />
        </Field>
        <Field label="nameAr">
          <input
            value={nameAr}
            onChange={(e) => setNameAr(e.target.value)}
            dir="rtl"
            maxLength={80}
            required
          />
        </Field>
        <Field label="defaultPriority">
          <select
            value={defaultPriority}
            onChange={(e) => setDefaultPriority(toPriority(e.target.value))}
          >
            {(["low", "normal", "high"] as const).map((level) => (
              <option key={level} value={level}>
                {t(level)}
              </option>
            ))}
          </select>
        </Field>
        <Field label="suggestedDestination">
          <select
            value={destinationId}
            onChange={(e) => setDestinationId(e.target.value)}
          >
            <option value="">{t("noDestination")}</option>
            {destinations.map((dest) => (
              <option key={dest.id} value={dest.id}>
                {dest.name}
                {dest.enabled ? "" : ` (${t("disabled")})`}
              </option>
            ))}
          </select>
        </Field>
        <Field label="displayOrder">
          <input
            type="number"
            min={0}
            max={10000}
            value={displayOrder}
            onChange={(e) => setDisplayOrder(e.target.value)}
            required
          />
        </Field>
      </div>
      <Field label="keywords">
        <input
          value={keywordsText}
          onChange={(e) => setKeywordsText(e.target.value)}
          placeholder={t("keywordsPlaceholder")}
        />
      </Field>
      <Field label="promptInstruction">
        <textarea
          value={promptInstruction}
          onChange={(e) => setPromptInstruction(e.target.value)}
          maxLength={400}
          rows={3}
        />
      </Field>
      <Field label="enabled">
        <input
          type="checkbox"
          checked={enabled}
          disabled={initial?.id === "other"}
          onChange={(e) => setEnabled(e.target.checked)}
        />
      </Field>
      {initial?.id === "other" && (
        <p className="muted-note">{t("otherProtectedNote")}</p>
      )}
      <div className="actions">
        <button className="primary">
          {t(initial ? "saveChanges" : "create")}
        </button>
        {initial && (
          <button type="button" onClick={onCancel}>
            {t("cancel")}
          </button>
        )}
      </div>
    </form>
  );
}

export function CategoriesPage() {
  const { ar, t } = useLocale();
  const secure = useSecured();
  const notify = useToast();
  const queryClient = useQueryClient();

  const categories = useQuery({
    queryKey: ["categories"],
    queryFn: api.categories,
  });
  const destinations = useQuery({
    queryKey: ["destinations"],
    queryFn: api.destinations,
  });

  const [editingId, setEditingId] = useState<string | null>(null);
  const [formResetSeq, setFormResetSeq] = useState(0);

  const destinationNames = new Map(
    (destinations.data?.items ?? []).map((d) => [d.id, d.name]),
  );
  const editing =
    (categories.data?.items ?? []).find((c) => c.id === editingId) ?? null;

  async function refreshAll() {
    setEditingId(null);
    setFormResetSeq((n) => n + 1);
    await Promise.all([
      categories.refetch(),
      queryClient.invalidateQueries({ queryKey: ["review-options"] }),
    ]);
  }

  function toggleEnabled(cat: Category) {
    secure(async () => {
      await api.updateCategory(cat.id, {
        expected_version: cat.version,
        name_en: cat.name_en,
        name_ar: cat.name_ar,
        keywords: cat.keywords,
        prompt_instruction: cat.prompt_instruction,
        default_priority: toPriority(cat.default_priority),
        default_destination_id: cat.default_destination_id ?? null,
        enabled: !cat.enabled,
        display_order: cat.display_order,
      });
      await refreshAll();
      notify(t("saved"));
    });
  }

  const columns: TableColumn<Category>[] = [
    {
      key: "id",
      header: t("identifier"),
      render: (c) => <code>{c.id}</code>,
    },
    {
      key: "name",
      header: t("name"),
      render: (c) => (
        <div>
          <strong>{ar ? c.name_ar : c.name_en}</strong>
          <div>
            <small className="muted-note">{ar ? c.name_en : c.name_ar}</small>
          </div>
        </div>
      ),
    },
    {
      key: "keywords",
      header: t("keywords"),
      render: (c) =>
        c.keywords.length > 0 ? (
          <span>{c.keywords.join(", ")}</span>
        ) : (
          <span className="muted-note">—</span>
        ),
    },
    {
      key: "priority",
      header: t("defaultPriority"),
      render: (c) => <StatusBadge value={c.default_priority} />,
    },
    {
      key: "destination",
      header: t("suggestedDestination"),
      render: (c) =>
        c.default_destination_id
          ? (destinationNames.get(c.default_destination_id) ??
            c.default_destination_id)
          : t("noDestination"),
    },
    {
      key: "status",
      header: t("status"),
      render: (c) => (
        <StatusBadge value={c.enabled ? "enabled" : "disabled"} />
      ),
    },
    {
      key: "actions",
      header: t("view"),
      className: "actions",
      render: (c) => (
        <>
          <button type="button" onClick={() => setEditingId(c.id)}>
            {t("edit")}
          </button>
          <button
            type="button"
            disabled={c.id === "other"}
            onClick={() => toggleEnabled(c)}
          >
            {t(c.enabled ? "disable" : "enable")}
          </button>
        </>
      ),
    },
  ];

  return (
    <Panel title="categories">
      <CategoryForm
        key={editing ? `edit-${editing.id}-v${editing.version}` : `create-${formResetSeq}`}
        initial={editing}
        destinations={destinations.data?.items ?? []}
        onCancel={() => setEditingId(null)}
        onSaved={refreshAll}
      />
      <Alert error={categories.error ?? destinations.error} />
      <DataTable
        columns={columns}
        rows={categories.data?.items}
        getKey={(c) => c.id}
        loading={categories.isPending}
      />
    </Panel>
  );
}
