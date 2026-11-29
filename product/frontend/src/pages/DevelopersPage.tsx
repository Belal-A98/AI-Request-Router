import { SyntheticIntakePanel } from "../components/SyntheticIntakePanel";
import { useMemo, useState, type FormEvent } from "react";
import { useQuery } from "@tanstack/react-query";
import { api, type Destination, type Source } from "../api/client";
import { Alert, Field, Panel } from "../components/common";
import { StatusBadge } from "../components/StatusBadge";
import { useToast } from "../components/ToastProvider";
import { useLocale } from "../i18n";
import {
  buildCanonicalPreimage,
  buildDeveloperSnippet,
  buildSamplePayload,
  computeHmacSha256Hex,
  generateNonce,
  type SignatureMode,
  type SnippetLanguage,
  type SnippetScenario,
} from "../utils/developerHub";

const SCENARIOS: readonly { id: SnippetScenario; labelKey: string }[] = [
  { id: "standard", labelKey: "devScenarioStandard" },
  { id: "mapped", labelKey: "devScenarioMapped" },
  { id: "signed", labelKey: "devScenarioSigned" },
];

const LANGUAGES: readonly { id: SnippetLanguage; label: string }[] = [
  { id: "curl", label: "cURL" },
  { id: "python", label: "Python" },
  { id: "node", label: "Node.js" },
];

const DEFAULT_OUTBOUND_BODY = JSON.stringify(
  {
    schema_version: 1,
    event_id: "dlv_sample_001",
    delivery_id: "dlv_sample_001",
    request_id: "req_sample_001",
    source_id: "web-portal",
    category: "billing",
    priority: "normal",
    status: "APPROVED",
    approved_at: "2026-11-25T12:00:00+00:00",
  },
  null,
  2,
);

export function DevelopersPage({ role }: { role: string }) {
  const { t } = useLocale();
  const notify = useToast();
  const isAdmin = role === "admin";

  const sourcesQuery = useQuery({
    queryKey: ["sources"],
    queryFn: api.sources,
    enabled: isAdmin,
  });
  const destinationsQuery = useQuery({
    queryKey: ["destinations"],
    queryFn: api.destinations,
    enabled: isAdmin,
  });

  const [scenario, setScenario] = useState<SnippetScenario>("standard");
  const [language, setLanguage] = useState<SnippetLanguage>("curl");
  const [baseUrl, setBaseUrl] = useState(() => window.location.origin);
  const [sourceId, setSourceId] = useState("web-portal");
  const [selectedSourceId, setSelectedSourceId] = useState("");
  const [idempotencyKey, setIdempotencyKey] = useState("idem-sample-2026-1004");
  const [customMapping, setCustomMapping] = useState<Record<string, string>>({
    external_id: "data.id",
    subject: "data.subject",
    message: "data.message",
  });

  const payloadJson = useMemo(
    () =>
      JSON.stringify(buildSamplePayload(scenario, customMapping), null, 2),
    [scenario, customMapping],
  );

  const snippet = useMemo(
    () =>
      buildDeveloperSnippet({
        scenario,
        language,
        baseUrl,
        sourceId,
        idempotencyKey,
        payloadJson,
      }),
    [scenario, language, baseUrl, sourceId, idempotencyKey, payloadJson],
  );

  const [sigMode, setSigMode] = useState<SignatureMode>("inbound");
  const [sigTimestamp, setSigTimestamp] = useState(() =>
    String(Math.floor(Date.now() / 1000)),
  );
  const [sigNonce, setSigNonce] = useState(() => generateNonce());
  const [sigDeliveryId, setSigDeliveryId] = useState("dlv_sample_001");
  const [sigBody, setSigBody] = useState(() =>
    JSON.stringify(buildSamplePayload("standard")),
  );
  const [sigSecret, setSigSecret] = useState("");
  const [candidateSignature, setCandidateSignature] = useState("");
  const [verificationOutput, setVerificationOutput] = useState<{
    computed: string;
    preimage: string;
    matched: boolean | null;
    formatValid: boolean;
  } | null>(null);
  const [computing, setComputing] = useState(false);

  const sourcesList: Source[] = sourcesQuery.data?.items ?? [];
  const destinationsList: Destination[] = destinationsQuery.data?.items ?? [];

  function selectConfiguredSource(id: string) {
    setSelectedSourceId(id);
    const chosen = sourcesList.find((item) => item.id === id);
    if (!chosen) return;
    setSourceId(chosen.id);
    if (chosen.connector_type === "mapped_webhook") {
      setScenario("mapped");
      setCustomMapping({
        external_id: chosen.field_mapping?.external_id ?? "external_id",
        subject: chosen.field_mapping?.subject ?? "subject",
        message: chosen.field_mapping?.message ?? "message",
      });
    } else if (chosen.webhook_secret_configured || chosen.webhook_key_id) {
      setScenario("signed");
    } else {
      setScenario("standard");
    }
  }

  function switchSigMode(next: SignatureMode) {
    setSigMode(next);
    setVerificationOutput(null);
    if (next === "outbound") {
      setSigBody(DEFAULT_OUTBOUND_BODY);
      setSigDeliveryId("dlv_sample_001");
    } else {
      setSigBody(JSON.stringify(buildSamplePayload(scenario, customMapping)));
    }
  }

  async function copyText(text: string) {
    await navigator.clipboard?.writeText(text);
    notify(t("copied"));
  }

  async function verifyOrComputeSignature(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!sigSecret) return;
    setComputing(true);
    try {
      const preimage = buildCanonicalPreimage({
        mode: sigMode,
        timestamp: sigTimestamp,
        nonce: sigNonce,
        deliveryId: sigDeliveryId,
        rawBody: sigBody,
      });
      const hex = await computeHmacSha256Hex(sigSecret, preimage);
      const computed = `sha256=${hex}`;
      const candidate = candidateSignature.trim();
      const formatValid =
        !candidate || /^sha256=[0-9a-f]{64}$/.test(candidate);
      const matched = candidate ? candidate === computed : null;
      setVerificationOutput({ computed, preimage, matched, formatValid });
    } finally {
      setComputing(false);
    }
  }

  return (
    <div className="settings-stack">
      <Alert error={sourcesQuery.error ?? destinationsQuery.error} />
      <Panel title="developers">
      {isAdmin && <SyntheticIntakePanel />}

        <div className="guide-stack">
          <p>{t("devIntro")}</p>
          <p className="muted-note">{t("guide")}</p>
          <p className="muted-note">{t("noGuarantee")}</p>
        </div>
      </Panel>

      <Panel
        title="devSnippetsTitle"
        actions={
          <button type="button" onClick={() => copyText(snippet)}>
            {t("devCopySnippet")}
          </button>
        }
      >
        <div className="settings-stack">
          <div className="dev-tabs" role="tablist" aria-label={t("devScenario")}>
            {SCENARIOS.map((item) => (
              <button
                key={item.id}
                type="button"
                role="tab"
                aria-selected={scenario === item.id}
                className={scenario === item.id ? "primary" : ""}
                onClick={() => setScenario(item.id)}
              >
                {t(item.labelKey)}
              </button>
            ))}
          </div>

          <div className="settings-grid">
            {isAdmin && sourcesList.length > 0 && (
              <Field label="devLoadSource">
                <select
                  value={selectedSourceId}
                  onChange={(e) => selectConfiguredSource(e.target.value)}
                >
                  <option value="">{t("devCustomSource")}</option>
                  {sourcesList.map((s) => (
                    <option key={s.id} value={s.id}>
                      {s.name} ({s.id} · {t(s.connector_type)})
                    </option>
                  ))}
                </select>
              </Field>
            )}
            <Field label="devBaseUrl">
              <input
                dir="ltr"
                value={baseUrl}
                onChange={(e) => setBaseUrl(e.target.value)}
              />
            </Field>
            <Field label="devSourceId">
              <input
                dir="ltr"
                value={sourceId}
                onChange={(e) => setSourceId(e.target.value)}
              />
            </Field>
            <Field label="devIdempotencyKey">
              <input
                dir="ltr"
                value={idempotencyKey}
                onChange={(e) => setIdempotencyKey(e.target.value)}
              />
            </Field>
          </div>

          {scenario === "mapped" && (
            <div className="settings-grid">
              <Field label="mapExternalId">
                <input
                  dir="ltr"
                  value={customMapping.external_id ?? ""}
                  onChange={(e) =>
                    setCustomMapping((prev) => ({
                      ...prev,
                      external_id: e.target.value,
                    }))
                  }
                />
              </Field>
              <Field label="mapSubject">
                <input
                  dir="ltr"
                  value={customMapping.subject ?? ""}
                  onChange={(e) =>
                    setCustomMapping((prev) => ({
                      ...prev,
                      subject: e.target.value,
                    }))
                  }
                />
              </Field>
              <Field label="mapMessage">
                <input
                  dir="ltr"
                  value={customMapping.message ?? ""}
                  onChange={(e) =>
                    setCustomMapping((prev) => ({
                      ...prev,
                      message: e.target.value,
                    }))
                  }
                />
              </Field>
            </div>
          )}

          <div className="dev-tabs" role="tablist" aria-label={t("devLanguage")}>
            {LANGUAGES.map((lang) => (
              <button
                key={lang.id}
                type="button"
                role="tab"
                aria-selected={language === lang.id}
                className={language === lang.id ? "primary" : ""}
                onClick={() => setLanguage(lang.id)}
              >
                {lang.label}
              </button>
            ))}
          </div>

          <pre className="code-block" dir="ltr">
            <code>{snippet}</code>
          </pre>
          <p className="muted-note">{t("devEnvVarNote")}</p>
        </div>
      </Panel>

      <Panel title="devHmacTitle">
        <div className="settings-stack">
          <p className="muted-note">{t("devHmacDesc")}</p>

          <div className="dev-tabs" role="tablist" aria-label={t("devHmacMode")}>
            <button
              type="button"
              role="tab"
              aria-selected={sigMode === "inbound"}
              className={sigMode === "inbound" ? "primary" : ""}
              onClick={() => switchSigMode("inbound")}
            >
              {t("devModeInbound")}
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={sigMode === "outbound"}
              className={sigMode === "outbound" ? "primary" : ""}
              onClick={() => switchSigMode("outbound")}
            >
              {t("devModeOutbound")}
            </button>
          </div>

          {sigMode === "outbound" && isAdmin && destinationsList.length > 0 && (
            <div className="dev-meta-strip">
              {destinationsList.slice(0, 4).map((d) => (
                <span key={d.id} className="version-pill">
                  <code>{d.name}</code> · <code>X-Key-ID: {d.signing_key_id || d.id}</code> (r
                  {d.revision})
                </span>
              ))}
            </div>
          )}

          <form onSubmit={verifyOrComputeSignature} className="settings-stack">
            <div className="settings-grid">
              <div className="field-with-action">
                <Field label="devTimestamp">
                  <input
                    dir="ltr"
                    value={sigTimestamp}
                    onChange={(e) => setSigTimestamp(e.target.value)}
                    required
                  />
                </Field>
                <button
                  type="button"
                  onClick={() =>
                    setSigTimestamp(String(Math.floor(Date.now() / 1000)))
                  }
                >
                  {t("devUseNow")}
                </button>
              </div>

              {sigMode === "inbound" ? (
                <div className="field-with-action">
                  <Field label="devNonce">
                    <input
                      dir="ltr"
                      value={sigNonce}
                      onChange={(e) => setSigNonce(e.target.value)}
                      required
                    />
                  </Field>
                  <button
                    type="button"
                    onClick={() => setSigNonce(generateNonce())}
                  >
                    {t("devGenerateNonce")}
                  </button>
                </div>
              ) : (
                <Field label="devDeliveryId">
                  <input
                    dir="ltr"
                    value={sigDeliveryId}
                    onChange={(e) => setSigDeliveryId(e.target.value)}
                    required
                  />
                </Field>
              )}

              <Field label="devSigningSecret">
                <input
                  dir="ltr"
                  type="password"
                  autoComplete="off"
                  value={sigSecret}
                  onChange={(e) => setSigSecret(e.target.value)}
                  placeholder="whsec_... / secret"
                  required
                />
              </Field>
              <Field label="devCandidateSig">
                <input
                  dir="ltr"
                  value={candidateSignature}
                  onChange={(e) => setCandidateSignature(e.target.value)}
                  placeholder="sha256=..."
                />
              </Field>
            </div>

            <div className="field">
              <label htmlFor="dev-raw-body">
                <span>{t("devRawBody")}</span>
              </label>
              <textarea
                id="dev-raw-body"
                dir="ltr"
                rows={5}
                value={sigBody}
                onChange={(e) => setSigBody(e.target.value)}
                required
              />
            </div>

            <div className="inline">
              <button
                type="submit"
                className="primary"
                disabled={computing || !sigSecret}
              >
                {t("devComputeVerify")}
              </button>
            </div>
          </form>

          {verificationOutput && (
            <div
              role="status"
              className={
                verificationOutput.matched === false ||
                !verificationOutput.formatValid
                  ? "probe-failure"
                  : "credential"
              }
            >
              <div className="credential-header">
                <p>{t("devComputedSig")}</p>
                <div className="inline">
                  {verificationOutput.matched !== null && (
                    <StatusBadge
                      value={verificationOutput.matched ? "VALID" : "INVALID"}
                    />
                  )}
                  <button
                    type="button"
                    onClick={() => copyText(verificationOutput.computed)}
                  >
                    {t("copy")}
                  </button>
                </div>
              </div>
              <input
                dir="ltr"
                readOnly
                aria-label={t("devComputedSig")}
                value={verificationOutput.computed}
              />
              {verificationOutput.matched !== null && (
                <p className="muted-note">
                  {verificationOutput.matched
                    ? t("devSigMatched")
                    : t("devSigMismatch")}
                </p>
              )}
              {!verificationOutput.formatValid && (
                <p className="muted-note">{t("devSigFormatWarn")}</p>
              )}
              <dl>
                <dt>{t("devPreimage")}</dt>
                <dd>
                  <code>{verificationOutput.preimage}</code>
                </dd>
              </dl>
            </div>
          )}
        </div>
      </Panel>
    </div>
  );
}
