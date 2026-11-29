import { useState, type FormEvent } from "react";
import { api, type AIConfig, type AIConnectionTest } from "../../api/client";
import { Alert, Field, useSecured } from "../common";
import { MetricCard } from "../MetricCard";
import { StatusBadge } from "../StatusBadge";
import { useToast } from "../ToastProvider";
import { useLocale } from "../../i18n";

export function AIConfigForm({
  initial,
  onSaved,
}: {
  initial: AIConfig;
  onSaved: () => Promise<void>;
}) {
  const { t } = useLocale();
  const secure = useSecured();
  const notify = useToast();

  const [mode, setMode] = useState<"rules" | "llm" | "hybrid">(
    initial.classifier_mode,
  );
  const [baseUrl, setBaseUrl] = useState(initial.base_url);
  const [model, setModel] = useState(initial.model);
  const [allowPrivate, setAllowPrivate] = useState(
    initial.allow_private_endpoint,
  );
  const [apiKey, setApiKey] = useState("");
  const [clearKey, setClearKey] = useState(false);
  const [dailyBudget, setDailyBudget] = useState(
    String(initial.daily_budget_microunits),
  );
  const [reservation, setReservation] = useState(
    String(initial.reservation_microunits),
  );
  const [inputCost, setInputCost] = useState(
    String(initial.input_cost_microunits),
  );
  const [outputCost, setOutputCost] = useState(
    String(initial.output_cost_microunits),
  );
  const [priceRef, setPriceRef] = useState(initial.price_reference);
  const [consent, setConsent] = useState(initial.operator_consent);
  const [error, setError] = useState<unknown>(null);
  const [saving, setSaving] = useState(false);
  const [testResult, setTestResult] = useState<AIConnectionTest | null>(null);
  const [testing, setTesting] = useState(false);

  const used = initial.budget_today.used_microunits;
  const reserved = initial.budget_today.reserved_microunits;
  const overrun = initial.budget_today.overrun_microunits ?? 0;
  const overrunAlert = initial.budget_today.overrun_alert || overrun > 0;
  const cap = initial.budget_today.limit_microunits;
  const usedPct =
    cap > 0 ? Math.min(100, Math.round(((used + reserved) / cap) * 100)) : 0;

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError(null);
    secure(async () => {
      setSaving(true);
      try {
        await api.updateAiConfig({
          expected_version: initial.version,
          classifier_mode: mode,
          base_url: baseUrl.trim(),
          model: model.trim(),
          allow_private_endpoint: allowPrivate,
          api_key: apiKey.trim() ? apiKey.trim() : undefined,
          clear_api_key: clearKey,
          daily_budget_microunits: Number(dailyBudget) || 0,
          reservation_microunits: Number(reservation) || 0,
          input_cost_microunits: Number(inputCost) || 0,
          output_cost_microunits: Number(outputCost) || 0,
          price_reference: priceRef.trim(),
          operator_consent: consent,
        });
        await onSaved();
        notify(t("saved"));
      } catch (e) {
        setError(e);
        throw e;
      } finally {
        setSaving(false);
      }
    });
  }

  function runConnectionTest() {
    setError(null);
    setTesting(true);
    secure(async () => {
      try {
        const res = await api.testAiConnection({
          base_url: baseUrl.trim(),
          model: model.trim(),
          api_key: apiKey.trim() ? apiKey.trim() : undefined,
          allow_private_endpoint: allowPrivate,
        });
        setTestResult(res);
      } catch (e) {
        setError(e);
        throw e;
      } finally {
        setTesting(false);
      }
    });
  }

  return (
    <div className="settings-stack">
      <div className="metrics">
        <MetricCard
          label={t("aiUsed")}
          value={used}
          statusKey="APPROVED"
          sharePercent={cap > 0 ? usedPct : undefined}
        />
        <MetricCard label={t("aiReserved")} value={reserved} statusKey="CLAIMED" />
        <MetricCard label={t("aiLimit")} value={cap} statusKey="COMPLETED" />
      </div>

      {overrunAlert && (
        <div role="status" className="probe-failure">
          <strong>{t("aiOverrunAlertTitle")}</strong>
          <p className="muted-note">
            {t("aiOverrunMicrounits")}: <code>{overrun}</code>
          </p>
        </div>
      )}

      <dl className="settings-meta">
        <dt>{t("aiConfigSource")}</dt>
        <dd>
          <StatusBadge
            value={initial.source === "database" ? "aiSourceDb" : "aiSourceEnv"}
          />
        </dd>
        <dt>{t("aiApiKey")}</dt>
        <dd>
          <StatusBadge
            value={initial.api_key_configured ? "enabled" : "aiKeyMissing"}
          />
        </dd>
      </dl>

      <p className="muted-note">{t("aiProbeConservativeNote")}</p>
      <p className="muted-note">{t("aiBudgetUnitsNote")}</p>

      <form className="stack" onSubmit={submit}>
        <div className="settings-grid">
          <Field label="mode">
            <select
              name="classifier_mode"
              value={mode}
              onChange={(e) =>
                setMode(e.target.value as "rules" | "llm" | "hybrid")
              }
            >
              <option value="rules">{t("rules")}</option>
              <option value="hybrid">{t("hybrid")}</option>
              <option value="llm">{t("llm")}</option>
            </select>
          </Field>
          <Field label="aiModel">
            <input
              name="model"
              value={model}
              onChange={(e) => setModel(e.target.value)}
              required
              maxLength={120}
            />
          </Field>
          <Field label="aiProviderUrl">
            <input
              name="base_url"
              type="url"
              value={baseUrl}
              onChange={(e) => setBaseUrl(e.target.value)}
              required
              maxLength={500}
            />
          </Field>
          <Field label="aiApiKey">
            <input
              name="api_key"
              type="password"
              autoComplete="new-password"
              value={apiKey}
              disabled={clearKey}
              placeholder={
                initial.api_key_configured
                  ? t("aiKeyConfigured")
                  : t("aiKeyMissing")
              }
              onChange={(e) => setApiKey(e.target.value)}
              maxLength={512}
            />
          </Field>
        </div>

        <div className="settings-grid">
          <Field label="aiDailyBudget">
            <input
              name="daily_budget"
              type="number"
              min={0}
              max={2000000000}
              value={dailyBudget}
              onChange={(e) => setDailyBudget(e.target.value)}
              required
            />
          </Field>
          <Field label="aiReservation">
            <input
              name="reservation"
              type="number"
              min={0}
              max={100000000}
              value={reservation}
              onChange={(e) => setReservation(e.target.value)}
              required
            />
          </Field>
          <Field label="aiInputCost">
            <input
              name="input_cost"
              type="number"
              min={0}
              max={1000000}
              value={inputCost}
              onChange={(e) => setInputCost(e.target.value)}
              required
            />
          </Field>
          <Field label="aiOutputCost">
            <input
              name="output_cost"
              type="number"
              min={0}
              max={1000000}
              value={outputCost}
              onChange={(e) => setOutputCost(e.target.value)}
              required
            />
          </Field>
          <Field label="aiPriceRef">
            <input
              name="price_reference"
              value={priceRef}
              onChange={(e) => setPriceRef(e.target.value)}
              maxLength={120}
            />
          </Field>
        </div>

        <div className="checkbox-group">
          <label className="checkbox-row">
            <input
              type="checkbox"
              checked={allowPrivate}
              onChange={(e) => setAllowPrivate(e.target.checked)}
            />
            <span>{t("aiAllowPrivate")}</span>
          </label>
          <label className="checkbox-row">
            <input
              type="checkbox"
              checked={consent}
              onChange={(e) => setConsent(e.target.checked)}
            />
            <span>{t("aiConsent")}</span>
          </label>
          {initial.api_key_configured && (
            <label className="checkbox-row">
              <input
                type="checkbox"
                checked={clearKey}
                onChange={(e) => {
                  setClearKey(e.target.checked);
                  if (e.target.checked) setApiKey("");
                }}
              />
              <span>{t("aiClearKey")}</span>
            </label>
          )}
        </div>

        <Alert error={error} />

        <div className="actions">
          <button className="primary" type="submit" disabled={saving}>
            {t(saving ? "loading" : "aiSave")}
          </button>
          <button type="button" onClick={runConnectionTest} disabled={testing}>
            {t(testing ? "loading" : "aiTest")}
          </button>
        </div>
      </form>

      {testResult && (
        <div
          className={testResult.ok ? "credential" : "probe-failure"}
          role="status"
        >
          <div className="actions">
            <StatusBadge value={testResult.ok ? "active" : "FAILED"} />
            <strong>
              {t(testResult.ok ? "aiTestPassed" : "aiTestFailed")}
            </strong>
            <small>
              {t("aiLatency")}: {testResult.latency_ms}ms
            </small>
          </div>
          {testResult.ok ? (
            <p className="muted-note">
              {t(testResult.category ?? "other")} ط¢آ·{" "}
              {t(testResult.priority ?? "normal")} — {testResult.reason}
            </p>
          ) : (
            <p className="muted-note">
              <code>{testResult.error_code ?? "ERROR"}</code>
            </p>
          )}
        </div>
      )}
    </div>
  );
}
