import { useState } from "react";
import { useLocale } from "../i18n";

export function KeyRevealBanner({
  secret,
  label = "key",
  onDismiss,
}: {
  secret: string | null;
  label?: string;
  onDismiss: () => void;
}) {
  const { t } = useLocale();
  const [copiedSecret, setCopiedSecret] = useState<string | null>(null);

  if (!secret) return null;

  const isCopied = copiedSecret === secret;

  async function copySecret() {
    if (!secret) return;
    try {
      await navigator.clipboard?.writeText(secret);
      setCopiedSecret(secret);
    } catch {
      setCopiedSecret(null);
    }
  }

  return (
    <div className="credential" role="status">
      <div className="credential-header">
        <p>{t(label)}</p>
        <div className="actions">
          <button type="button" onClick={copySecret}>
            {t(isCopied ? "copied" : "copy")}
          </button>
          <button type="button" onClick={onDismiss}>
            {t("dismiss")}
          </button>
        </div>
      </div>
      <input readOnly aria-label={t(label)} value={secret} />
    </div>
  );
}
