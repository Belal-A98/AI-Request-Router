import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api, type ProviderProfile } from "../api/client";
import { Alert, Field, Loading, Panel, useSecured } from "../components/common";
import { ProviderEditor } from "../components/providers/ProviderEditor";
import { StatusBadge } from "../components/StatusBadge";
import { useLocale } from "../i18n";

export function ProvidersPage() {
  const { ar, t } = useLocale();
  const text = (en: string, arabic: string) => (ar ? arabic : en);
  const secure = useSecured();
  const profiles = useQuery({
    queryKey: ["provider-profiles"],
    queryFn: api.providerProfiles,
  });
  const [editor, setEditor] = useState<ProviderProfile | "new" | null>(null);
  const [name, setName] = useState("Current provider");
  const [result, setResult] = useState<{ ok: boolean; note: string } | null>(
    null,
  );
  async function saved() {
    setEditor(null);
    await profiles.refetch();
  }
  return (
    <Panel
      title="providerProfiles"
      actions={
        <button type="button" onClick={() => setEditor("new")}>
          {text("Add provider profile", "إضافة إعداد مزود")}
        </button>
      }
    >
      <p>
        {text(
          "Connect multiple OpenAI-compatible providers or models. Describe each model's capabilities and instructions, then select it in routing policies.",
          "اربط عدة مزودين أو نماذج متوافقة مع OpenAI، واكتب قدراتها وتوجيهاتها ثم استخدمها في سياسات التوجيه.",
        )}
      </p>
      <p className="muted-note">
        {text(
          "Live tests use the shared AI budget and send synthetic content. The global AI settings control processing consent and the daily limit.",
          "تستخدم التجارب الحصة المشتركة وترسل محتوى اصطناعياً. الإعدادات العامة تتحكم بموافقة المعالجة والحد اليومي.",
        )}
      </p>
      <div className="filters">
        <Field label={text("Imported profile name", "اسم الإعداد المستورد")}>
          <input
            maxLength={80}
            value={name}
            onChange={(e) => setName(e.target.value)}
          />
        </Field>
        <button
          type="button"
          disabled={!name.trim()}
          onClick={() =>
            secure(async () => {
              await api.importProviderProfile(name);
              await profiles.refetch();
            })
          }
        >
          {text("Import current provider", "استيراد المزود الحالي")}
        </button>
      </div>
      <Alert error={profiles.error} />
      {editor && (
        <ProviderEditor
          key={editor === "new" ? "new" : editor.id}
          initial={editor === "new" ? undefined : editor}
          onSaved={saved}
          onCancel={() => setEditor(null)}
        />
      )}
      {result && (
        <p role="status">
          {result.ok
            ? text("Live classification succeeded. ", "نجح التصنيف الحي. ")
            : text("Live test failed. ", "فشل الاختبار الحي. ")}
          {result.note}
        </p>
      )}
      {profiles.isPending ? (
        <Loading />
      ) : (
        <div className="stack">
          {profiles.data?.items.map((profile) => (
            <article className="proposal" key={profile.id}>
              <h3>{profile.name}</h3>
              <p>
                <code>{profile.model}</code> · {profile.base_url}
              </p>
              <div className="actions">
                <StatusBadge value={profile.enabled ? "enabled" : "disabled"} />
                <span>
                  {text("Key stored", "المفتاح محفوظ")}:{" "}
                  {profile.api_key_configured ? t("yes") : t("no")}
                </span>
                <span>
                  {t("version")}: {profile.version}
                </span>
              </div>
              <p>
                {profile.capabilities ||
                  text(
                    "Add capability notes before generating a routing draft.",
                    "أضف وصف القدرات قبل توليد مسودة التوجيه.",
                  )}
              </p>
              <div className="actions">
                <button type="button" onClick={() => setEditor(profile)}>
                  {t("edit")}
                </button>
                <button
                  type="button"
                  disabled={!profile.enabled}
                  onClick={() =>
                    secure(async () => {
                      setResult(
                        await api.testProviderProfile(
                          profile.id,
                          profile.version,
                        ),
                      );
                    })
                  }
                >
                  {text("Test provider", "اختبار المزود")}
                </button>
              </div>
            </article>
          ))}
        </div>
      )}
    </Panel>
  );
}
