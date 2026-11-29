import { useState, type FormEvent } from "react";
import {
  api,
  type ProviderProfile,
  type ProviderProfileInput,
} from "../../api/client";
import { Alert, Field, useSecured } from "../common";
import { useLocale } from "../../i18n";

export function ProviderEditor({
  initial,
  onSaved,
  onCancel,
}: {
  initial?: ProviderProfile;
  onSaved: () => Promise<void>;
  onCancel: () => void;
}) {
  const { ar, t } = useLocale();
  const text = (en: string, arabic: string) => (ar ? arabic : en);
  const secure = useSecured();
  const [error, setError] = useState<unknown>(null);
  const [saving, setSaving] = useState(false);
  const [form, setForm] = useState<ProviderProfileInput>({
    clear_api_key: false,
    expected_version: initial?.version ?? 0,
    name: initial?.name ?? "",
    base_url: initial?.base_url ?? "https://api.openai.com/v1",
    model: initial?.model ?? "",
    capabilities: initial?.capabilities ?? "",
    instructions: initial?.instructions ?? "",
    enabled: initial?.enabled ?? false,
    allow_private_endpoint: initial?.allow_private_endpoint ?? false,
    operator_consent: initial?.operator_consent ?? false,
    input_cost_microunits: initial?.input_cost_microunits ?? 1,
    output_cost_microunits: initial?.output_cost_microunits ?? 1,
    price_reference:
      initial?.price_reference ?? "Same accounting units as global AI budget",
  });
  const set = (patch: Partial<ProviderProfileInput>) =>
    setForm((old) => ({ ...old, ...patch }));
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError(null);
    secure(async () => {
      setSaving(true);
      try {
        await api.saveProviderProfile(initial?.id, form);
        set({ api_key: undefined });
        await onSaved();
      } catch (e) {
        setError(e);
        throw e;
      } finally {
        setSaving(false);
      }
    });
  }
  return (
    <form className="stack" onSubmit={submit}>
      <p className="muted-note">
        {text(
          "Profiles share the global daily budget. Use the same accounting units for every model. Editing a referenced profile requires previewing and reactivating its policy.",
          "تشترك النماذج في الميزانية اليومية العامة وبوحدات محاسبية موحدة. تعديل نموذج مستخدم يتطلب تجربة سياسته وإعادة تفعيلها.",
        )}
      </p>
      <div className="filters">
        <Field label={text("Profile name", "اسم إعداد المزود")}>
          <input
            required
            maxLength={80}
            value={form.name}
            onChange={(e) => set({ name: e.target.value })}
          />
        </Field>
        <Field label={text("API base URL", "عنوان واجهة المزود")}>
          <input
            type="url"
            required
            maxLength={500}
            value={form.base_url}
            onChange={(e) => set({ base_url: e.target.value })}
          />
        </Field>
        <Field label={text("Model identifier", "معرف النموذج")}>
          <input
            required
            maxLength={120}
            value={form.model}
            onChange={(e) => set({ model: e.target.value })}
          />
        </Field>
        <Field label={text("New API key", "مفتاح API جديد")}>
          <input
            type="password"
            autoComplete="new-password"
            maxLength={4096}
            value={form.api_key ?? ""}
            onChange={(e) => set({ api_key: e.target.value || undefined })}
            placeholder={
              initial?.api_key_configured
                ? text(
                    "Leave empty to keep the stored key",
                    "اتركه فارغاً للاحتفاظ بالمفتاح",
                  )
                : ""
            }
          />
        </Field>
        <Field
          label={text(
            "Input cost per token (configured units)",
            "تكلفة توكن الإدخال بالوحدات المهيأة",
          )}
        >
          <input
            type="number"
            required
            min={1}
            max={1000000}
            value={form.input_cost_microunits}
            onChange={(e) =>
              set({ input_cost_microunits: Number(e.target.value) })
            }
          />
        </Field>
        <Field
          label={text(
            "Output cost per token (configured units)",
            "تكلفة توكن الإخراج بالوحدات المهيأة",
          )}
        >
          <input
            type="number"
            required
            min={1}
            max={1000000}
            value={form.output_cost_microunits}
            onChange={(e) =>
              set({ output_cost_microunits: Number(e.target.value) })
            }
          />
        </Field>
        <Field
          label={text("Pricing / quota reference", "مرجع التسعير أو الحصة")}
        >
          <input
            required
            maxLength={500}
            value={form.price_reference}
            onChange={(e) => set({ price_reference: e.target.value })}
          />
        </Field>
      </div>
      <Field
        label={text(
          "Capabilities and intended tasks",
          "قدرات النموذج والمهام المناسبة",
        )}
      >
        <textarea
          maxLength={1500}
          value={form.capabilities}
          onChange={(e) => set({ capabilities: e.target.value })}
        />
      </Field>
      <p className="muted-note">
        {text(
          "Describe strengths for the policy draft assistant. These descriptions are not proof of accuracy.",
          "اكتب القدرات ليستعين بها مساعد إنشاء السياسات؛ الوصف لا يثبت دقة النموذج.",
        )}
      </p>
      <Field
        label={text(
          "Instructions sent to this model",
          "التوجيهات المرسلة لهذا النموذج",
        )}
      >
        <textarea
          maxLength={2000}
          value={form.instructions}
          onChange={(e) => set({ instructions: e.target.value })}
        />
      </Field>
      <div className="filters">
        <Field label={text("Enabled profile", "تفعيل إعداد المزود")}>
          <input
            type="checkbox"
            checked={form.enabled}
            onChange={(e) => set({ enabled: e.target.checked })}
          />
        </Field>
        <Field
          label={text(
            "Consent to sending request content to this provider",
            "الموافقة على إرسال محتوى الطلبات لهذا المزود",
          )}
        >
          <input
            type="checkbox"
            checked={form.operator_consent}
            onChange={(e) => set({ operator_consent: e.target.checked })}
          />
        </Field>
        <Field
          label={text(
            "Allow an explicitly trusted private endpoint",
            "السماح بعنوان داخلي موثوق صراحة",
          )}
        >
          <input
            type="checkbox"
            checked={form.allow_private_endpoint}
            onChange={(e) => set({ allow_private_endpoint: e.target.checked })}
          />
        </Field>
        {initial?.api_key_configured && (
          <Field label={text("Remove stored key", "إزالة المفتاح المحفوظ")}>
            <input
              type="checkbox"
              checked={form.clear_api_key ?? false}
              onChange={(e) =>
                set({ clear_api_key: e.target.checked, api_key: undefined })
              }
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
