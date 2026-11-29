import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import {
  api,
  type PolicyDocument,
  type PolicyPreview,
  type PolicySample,
  type PolicyView,
} from "../api/client";
import { Alert, Field, Loading, Panel, useSecured } from "../components/common";
import { DecisionSummary } from "../components/automation/DecisionSummary";
import { PolicyRuleEditor } from "../components/automation/PolicyRuleEditor";
import { useLocale } from "../i18n";

function Editor({ initial }: { initial: PolicyView }) {
  const { ar, t } = useLocale();
  const text = (en: string, arabic: string) => (ar ? arabic : en);
  const secure = useSecured();
  const profiles = useQuery({
    queryKey: ["provider-profiles"],
    queryFn: api.providerProfiles,
  });
  const options = useQuery({
    queryKey: ["review-options"],
    queryFn: api.options,
  });
  const [state, setState] = useState(initial);
  const [document, setDocument] = useState<PolicyDocument>(initial.draft);
  const [dirty, setDirty] = useState(false),
    [epoch, setEpoch] = useState(0);
  const [error, setError] = useState<unknown>(null),
    [busy, setBusy] = useState(false);
  const [warnings, setWarnings] = useState<string[]>([]);
  const [preview, setPreview] = useState<PolicyPreview | null>(null);
  const [sample, setSample] = useState<PolicySample>({
    source_id: "default",
    subject: "Invoice copy",
    message: "Please send a copy of my invoice.",
    category: "billing",
    priority: "normal",
    confidence: 0.99,
    mode: "llm",
    profile_id: null,
    fallback: false,
  });
  function change(next: PolicyDocument) {
    setDocument(next);
    setDirty(true);
    setPreview(null);
  }
  function action(fn: () => Promise<void>) {
    setError(null);
    secure(async () => {
      setBusy(true);
      try {
        await fn();
      } catch (e) {
        setError(e);
        throw e;
      } finally {
        setBusy(false);
      }
    });
  }
  function saved(next: PolicyView) {
    setState(next);
    setDocument(next.draft);
    setDirty(false);
    setPreview(null);
    setEpoch((n) => n + 1);
  }
  return (
    <div className="stack">
      <div className="proposal">
        <strong>
          {state.active_revision_id
            ? text("A policy is active", "توجد سياسة مفعلة")
            : text(
                "Human review is the default",
                "المراجعة البشرية هي الافتراضية",
              )}
        </strong>
        {state.active_revision_id && (
          <p>
            {text("Active revision", "النسخة المفعلة")}:{" "}
            <code>{state.active_revision_id}</code>
          </p>
        )}
        <p>
          {text(
            "Policies apply at classification time. Pausing restores the existing provider and human review for future classifications; previously approved deliveries remain valid.",
            "تطبق السياسات وقت التصنيف. إيقافها يعيد المزود الحالي والمراجعة البشرية للتصنيفات القادمة؛ تظل التسليمات المعتمدة سابقاً سارية.",
          )}
        </p>
        <button
          type="button"
          disabled={busy || !state.active_revision_id}
          onClick={() => {
            if (
              window.confirm(
                text(
                  "Pause routing and automatic approval?",
                  "إيقاف التوجيه والاعتماد الآلي؟",
                ),
              )
            )
              action(async () => saved(await api.suspendPolicy(state.version)));
          }}
        >
          {text("Pause automation and routing", "إيقاف الأتمتة والتوجيه")}
        </button>
      </div>
      <h3>{text("Describe what you want", "اكتب ما تريده")}</h3>
      <Field label={text("Policy instructions", "تعليمات السياسة")}>
        <textarea
          maxLength={4000}
          rows={5}
          value={document.instructions ?? ""}
          onChange={(e) =>
            change({ ...document, instructions: e.target.value })
          }
          placeholder="Use the fast model for invoice copies. Use the reasoning model for long technical requests. Always review refunds. Automatically approve normal-priority billing requests only above 0.98 confidence."
        />
      </Field>
      <p className="muted-note">
        {text(
          "Generate a draft to translate text into the explicit rules below. Descriptions and model confidence are not proof of quality. Generation uses the current AI provider and shared budget; it never activates a policy.",
          "ولّد مسودة لتحويل النص إلى القواعد المحددة أدناه. الوصف والثقة لا يثبتان الجودة. يستخدم التوليد المزود الحالي والميزانية المشتركة ولا يفعّل السياسة.",
        )}
      </p>
      <button
        type="button"
        disabled={busy || (document.instructions?.length ?? 0) < 10}
        onClick={() =>
          action(async () => {
            const result = await api.compilePolicy(document.instructions ?? "");
            change(result.document);
            setWarnings(result.warnings);
            setEpoch((n) => n + 1);
          })
        }
      >
        {text("Generate draft from text", "توليد مسودة من النص")}
      </button>
      {warnings.length > 0 && (
        <div role="status">
          {warnings.map((warning) => (
            <p key={warning}>{warning}</p>
          ))}
        </div>
      )}
      <Alert error={error ?? profiles.error ?? options.error} />
      <PolicyRuleEditor
        key={epoch}
        document={document}
        onChange={change}
        profiles={profiles.data?.items ?? []}
        options={options.data}
      />
      <div className="actions">
        <button
          type="button"
          className="primary"
          disabled={busy || !dirty}
          onClick={() =>
            action(async () =>
              saved(await api.savePolicy(state.version, document)),
            )
          }
        >
          {text("Save draft", "حفظ المسودة")}
        </button>
        <span>
          {dirty
            ? text(
                "Unsaved changes; save before preview",
                "تعديلات غير محفوظة؛ احفظها قبل التجربة",
              )
            : text("Draft saved", "المسودة محفوظة")}
        </span>
      </div>
      <h3>{text("Try a sample before activation", "جرّب عينة قبل التفعيل")}</h3>
      <div className="filters">
        <Field label={text("Sample source", "مصدر العينة")}>
          <select
            value={sample.source_id}
            onChange={(e) =>
              setSample({ ...sample, source_id: e.target.value })
            }
          >
            {options.data?.sources.map((source) => (
              <option key={source.id} value={source.id}>
                {source.name}
              </option>
            ))}
          </select>
        </Field>
        <Field label={text("Sample subject", "عنوان العينة")}>
          <input
            maxLength={200}
            value={sample.subject}
            onChange={(e) => setSample({ ...sample, subject: e.target.value })}
          />
        </Field>
        <Field label={text("Simulated category", "الفئة للمحاكاة")}>
          <select
            value={sample.category ?? ""}
            onChange={(e) => setSample({ ...sample, category: e.target.value })}
          >
            {options.data?.categories.map((category) => (
              <option key={category.id} value={category.id}>
                {ar ? category.name_ar : category.name_en}
              </option>
            ))}
          </select>
        </Field>
        <Field label={text("Simulated priority", "الأولوية للمحاكاة")}>
          <select
            value={sample.priority ?? "normal"}
            onChange={(e) => setSample({ ...sample, priority: e.target.value })}
          >
            {["low", "normal", "high"].map((priority) => (
              <option key={priority}>{priority}</option>
            ))}
          </select>
        </Field>
        <Field label={text("Simulated confidence", "الثقة للمحاكاة")}>
          <input
            type="number"
            min={0}
            max={1}
            step={0.01}
            value={sample.confidence ?? 0}
            onChange={(e) =>
              setSample({ ...sample, confidence: Number(e.target.value) })
            }
          />
        </Field>
        <Field label={text("Simulated classifier", "المصنف للمحاكاة")}>
          <select
            value={sample.mode}
            onChange={(e) => setSample({ ...sample, mode: e.target.value })}
          >
            <option value="llm">AI</option>
            <option value="rules">Rules</option>
          </select>
        </Field>
        <Field
          label={text("Simulated model profile", "إعداد النموذج للمحاكاة")}
        >
          <select
            value={sample.profile_id ?? ""}
            onChange={(e) =>
              setSample({ ...sample, profile_id: e.target.value || null })
            }
          >
            <option value="">
              {text("Current global provider", "المزود العام الحالي")}
            </option>
            {profiles.data?.items.map((profile) => (
              <option key={profile.id} value={profile.id}>
                {profile.name}
              </option>
            ))}
          </select>
        </Field>
      </div>
      <Field label={text("Sample message", "رسالة العينة")}>
        <textarea
          maxLength={10000}
          value={sample.message}
          onChange={(e) => setSample({ ...sample, message: e.target.value })}
        />
      </Field>
      <div className="actions">
        <button
          type="button"
          disabled={busy || dirty || !sample.subject || !sample.message}
          onClick={() =>
            action(async () =>
              setPreview(await api.previewPolicy(state.version, sample, false)),
            )
          }
        >
          {text("Simulate supplied classification", "محاكاة التصنيف المُدخل")}
        </button>
        <button
          type="button"
          disabled={busy || dirty || !sample.subject || !sample.message}
          onClick={() =>
            action(async () =>
              setPreview(await api.previewPolicy(state.version, sample, true)),
            )
          }
        >
          {text(
            "Test sample with live AI",
            "تجربة العينة بالذكاء الاصطناعي الحي",
          )}
        </button>
      </div>
      {preview && (
        <article className="proposal" role="status">
          <h3>
            {preview.review.action === "auto_approve"
              ? text("Would automatically approve", "سيُعتمد تلقائياً")
              : text("Would require human review", "سيتطلب مراجعة بشرية")}
          </h3>
          <DecisionSummary
            action={preview.review.action}
            reason={preview.review.reason}
            ruleName={
              document.review?.find(
                (rule) => rule.id === preview.review.rule_id,
              )?.name
            }
          />
          <p>{preview.notice}</p>
          <p>
            {text("Matched rule", "القاعدة المطابقة")}:{" "}
            {preview.review.rule_id ?? "—"}
          </p>
          <p>
            {text("Selected provider", "المزود المختار")}:{" "}
            {profiles.data?.items.find(
              (profile) => profile.id === preview.routing?.profile_id,
            )?.name ?? text("Current global provider", "المزود العام الحالي")}
          </p>
          {preview.classification && (
            <p>
              {preview.classification.category} ·{" "}
              {preview.classification.priority} ·{" "}
              {preview.classification.confidence}
            </p>
          )}
        </article>
      )}
      <button
        type="button"
        className="primary"
        disabled={
          busy || dirty || !preview || preview.version !== state.version
        }
        onClick={() => {
          if (
            window.confirm(
              text(
                "Activate this reviewed policy for future classifications?",
                "تفعيل السياسة المراجعة للتصنيفات القادمة؟",
              ),
            )
          )
            action(async () => saved(await api.activatePolicy(state.version)));
        }}
      >
        {text("Activate reviewed policy", "تفعيل السياسة بعد المراجعة")}
      </button>
      <details>
        <summary>
          {text(
            "Policy history and restore to draft",
            "سجل السياسات واستعادة مسودة",
          )}
        </summary>
        {state.history.map((revision) => (
          <p key={revision.id}>
            <code>{revision.id.slice(0, 8)}</code> · {revision.created_at}{" "}
            <button
              type="button"
              onClick={() => {
                change(revision.document);
                setEpoch((n) => n + 1);
              }}
            >
              {text("Restore as draft", "استعادة كمسودة")}
            </button>
          </p>
        ))}
      </details>
      <p className="muted-note">{t("confidenceDisclaimer")}</p>
    </div>
  );
}

export function AutomationPage() {
  const policy = useQuery({
    queryKey: ["automation-policy"],
    queryFn: api.policy,
    refetchOnMount: "always",
    refetchOnWindowFocus: false,
  });
  return (
    <Panel title="reviewPolicies">
      <Alert error={policy.error} />
      {policy.isPending || policy.isFetching ? (
        <Loading />
      ) : (
        policy.data && <Editor initial={policy.data} />
      )}
    </Panel>
  );
}
