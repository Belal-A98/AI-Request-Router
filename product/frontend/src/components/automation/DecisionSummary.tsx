import { useLocale } from "../../i18n";

const reasons: Record<string, [string, string]> = {
  MANUAL_RULE: [
    "An explicit human-review rule matched.",
    "طابقت قاعدة صريحة للمراجعة البشرية.",
  ],
  PROVIDER_FALLBACK: [
    "A provider failed or a fallback was used, so a person must review this request.",
    "تعذر مزود أو استُخدم بديل؛ لذلك يحتاج الطلب إلى مراجعة بشرية.",
  ],
  NO_ELIGIBLE_AUTO_RULE: [
    "No automatic rule satisfied all conditions, including the confidence threshold and model scope.",
    "لم تستوف أي قاعدة آلية جميع الشروط، بما فيها الثقة ونطاق النماذج.",
  ],
  MATCHED_AUTO_RULE: [
    "The activated policy explicitly authorized this classification and destination.",
    "سمحت السياسة المفعلة صراحة بهذا التصنيف والوجهة.",
  ],
  PROFILE_CHANGED: [
    "Model settings changed while processing. Review is required.",
    "تغيرت إعدادات النموذج أثناء المعالجة؛ المراجعة مطلوبة.",
  ],
  POLICY_CHANGED: [
    "The policy changed or was paused while processing.",
    "تغيرت السياسة أو أوقفت أثناء المعالجة.",
  ],
  DESTINATION_NOT_READY: [
    "The destination needs setup or its approved configuration changed.",
    "الوجهة تحتاج إعداداً أو تغيرت إعداداتها المعتمدة.",
  ],
  CATEGORY_DISABLED: [
    "This category is no longer enabled.",
    "لم تعد هذه الفئة مفعلة.",
  ],
  SOURCE_DISABLED: ["This request source is disabled.", "مصدر الطلب معطل."],
};

export function DecisionSummary({
  action,
  reason,
  ruleName,
  preview = false,
}: {
  action: string;
  reason: string;
  ruleName?: string;
  preview?: boolean;
}) {
  const { ar } = useLocale();
  const automatic = action === "auto_approve";
  const title = preview
    ? automatic
      ? ["Would automatically approve", "سيُعتمد تلقائياً"]
      : ["Would require human review", "سيتطلب مراجعة بشرية"]
    : automatic
      ? ["Policy authorized automatic approval", "سمحت السياسة بالاعتماد الآلي"]
      : ["Human review required", "المراجعة البشرية مطلوبة"];
  const explanation = reasons[reason] ?? [
    "Review the request and its activity log.",
    "راجع الطلب وسجل إجراءاته.",
  ];
  return (
    <div>
      <h3>{title[ar ? 1 : 0]}</h3>
      <p>{explanation[ar ? 1 : 0]}</p>
      {ruleName && <small>{ruleName}</small>}
    </div>
  );
}
