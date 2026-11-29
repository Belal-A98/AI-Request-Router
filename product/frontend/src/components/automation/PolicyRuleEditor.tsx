import { useState } from "react";
import {
  api,
  type PolicyDocument,
  type PolicyMatch,
  type ProviderProfile,
  type ReviewPolicyRule,
  type RoutingPolicyRule,
} from "../../api/client";
import { Field } from "../common";
import { useLocale } from "../../i18n";

const DEFAULT_MATCH: PolicyMatch = { min_characters: 0, max_characters: 10200 };
function mergeMatch(
  current: PolicyMatch | undefined,
  patch: Partial<PolicyMatch>,
): PolicyMatch {
  return {
    ...current,
    ...patch,
    min_characters: patch.min_characters ?? current?.min_characters ?? 0,
    max_characters: patch.max_characters ?? current?.max_characters ?? 10200,
  };
}

type Options = Awaited<ReturnType<typeof api.options>>;
function Words({
  label,
  values,
  onChange,
}: {
  label: string;
  values: string[];
  onChange: (values: string[]) => void;
}) {
  const [raw, setRaw] = useState(values.join(", "));
  return (
    <Field label={label}>
      <input
        value={raw}
        maxLength={2000}
        onChange={(e) => {
          setRaw(e.target.value);
          onChange(
            e.target.value
              .split(",")
              .map((word) => word.trim())
              .filter(Boolean),
          );
        }}
      />
    </Field>
  );
}

function Conditions({
  match,
  onChange,
  options,
  afterClassification,
}: {
  match: PolicyMatch;
  onChange: (patch: Partial<PolicyMatch>) => void;
  options?: Options;
  afterClassification: boolean;
}) {
  const { ar } = useLocale();
  const text = (en: string, arabic: string) => (ar ? arabic : en);
  return (
    <>
      <div className="filters">
        <Field
          label={text(
            "Sources (none means all)",
            "المصادر؛ عدم الاختيار يعني الكل",
          )}
        >
          <select
            multiple
            value={match.source_ids ?? []}
            onChange={(e) =>
              onChange({
                source_ids: Array.from(
                  e.target.selectedOptions,
                  (option) => option.value,
                ),
              })
            }
          >
            {options?.sources.map((source) => (
              <option key={source.id} value={source.id}>
                {source.name}
              </option>
            ))}
          </select>
        </Field>
        <Words
          label={text(
            "Any of these words or phrases",
            "أي من الكلمات أو العبارات",
          )}
          values={match.keywords_any ?? []}
          onChange={(keywords_any) => onChange({ keywords_any })}
        />
        <Words
          label={text(
            "All of these words or phrases",
            "جميع الكلمات أو العبارات",
          )}
          values={match.keywords_all ?? []}
          onChange={(keywords_all) => onChange({ keywords_all })}
        />
        <Words
          label={text(
            "Exclude these words or phrases",
            "استبعاد هذه الكلمات أو العبارات",
          )}
          values={match.keywords_none ?? []}
          onChange={(keywords_none) => onChange({ keywords_none })}
        />
        <Field
          label={text("Minimum content characters", "الحد الأدنى لطول المحتوى")}
        >
          <input
            type="number"
            min={0}
            max={10200}
            value={match.min_characters ?? 0}
            onChange={(e) =>
              onChange({ min_characters: Number(e.target.value) })
            }
          />
        </Field>
        <Field
          label={text("Maximum content characters", "الحد الأقصى لطول المحتوى")}
        >
          <input
            type="number"
            min={1}
            max={10200}
            value={match.max_characters ?? 10200}
            onChange={(e) =>
              onChange({ max_characters: Number(e.target.value) })
            }
          />
        </Field>
      </div>
      <small>
        {text(
          "Separate phrases with commas. Matching is case-insensitive; every condition must hold. No regular expressions or executable code.",
          "افصل العبارات بفواصل. المطابقة لا تتأثر بحالة الأحرف ويجب تحقق جميع الشروط. لا تستخدم تعبيرات منتظمة أو أكواداً.",
        )}
      </small>
      {afterClassification && (
        <div className="filters">
          <Field label={text("Categories", "الفئات")}>
            <select
              multiple
              value={match.categories ?? []}
              onChange={(e) =>
                onChange({
                  categories: Array.from(
                    e.target.selectedOptions,
                    (option) => option.value,
                  ),
                })
              }
            >
              {options?.categories.map((category) => (
                <option key={category.id} value={category.id}>
                  {ar ? category.name_ar : category.name_en}
                </option>
              ))}
            </select>
          </Field>
          <Field label={text("Priorities", "الأولويات")}>
            <select
              multiple
              value={match.priorities ?? []}
              onChange={(e) =>
                onChange({
                  priorities: Array.from(
                    e.target.selectedOptions,
                    (option) => option.value,
                  ),
                })
              }
            >
              {["low", "normal", "high"].map((priority) => (
                <option key={priority}>{priority}</option>
              ))}
            </select>
          </Field>
        </div>
      )}
    </>
  );
}

export function PolicyRuleEditor({
  document,
  onChange,
  profiles,
  options,
}: {
  document: PolicyDocument;
  onChange: (document: PolicyDocument) => void;
  profiles: ProviderProfile[];
  options?: Options;
}) {
  const { ar, t } = useLocale();
  const text = (en: string, arabic: string) => (ar ? arabic : en);
  const routes = document.routing ?? [],
    reviews = document.review ?? [];
  function routeAt(index: number, patch: Partial<RoutingPolicyRule>) {
    onChange({
      ...document,
      routing: routes.map((rule, i) =>
        i === index ? { ...rule, ...patch } : rule,
      ),
    });
  }
  function reviewAt(index: number, patch: Partial<ReviewPolicyRule>) {
    onChange({
      ...document,
      review: reviews.map((rule, i) =>
        i === index ? { ...rule, ...patch } : rule,
      ),
    });
  }
  function move(kind: "routing" | "review", index: number) {
    if (!index) return;
    if (kind === "routing") {
      const next = [...routes];
      [next[index - 1], next[index]] = [next[index], next[index - 1]];
      onChange({ ...document, routing: next });
    } else {
      const next = [...reviews];
      [next[index - 1], next[index]] = [next[index], next[index - 1]];
      onChange({ ...document, review: next });
    }
  }
  return (
    <div className="stack">
      <h3>{text("Model routing rules", "قواعد اختيار النموذج")}</h3>
      <p>
        {text(
          "First matching route wins. Without a match, the existing global provider is used. Routing runs before category or priority is known.",
          "تُستخدم أول قاعدة مطابقة، وإلا يُستخدم المزود العام الحالي. التوجيه يسبق معرفة الفئة والأولوية.",
        )}
      </p>
      <button
        type="button"
        disabled={!profiles.length || routes.length >= 20}
        onClick={() =>
          onChange({
            ...document,
            routing: [
              ...routes,
              {
                id: "route-" + crypto.randomUUID(),
                name: "New routing rule",
                match: { ...DEFAULT_MATCH },
                profile_id: profiles[0].id,
                fallback_profile_id: null,
              },
            ],
          })
        }
      >
        {text("Add routing rule", "إضافة قاعدة توجيه")}
      </button>
      {routes.map((rule, index) => (
        <article className="proposal stack" key={rule.id}>
          <Field label={text("Routing rule name", "اسم قاعدة التوجيه")}>
            <input
              required
              maxLength={120}
              value={rule.name}
              onChange={(e) => routeAt(index, { name: e.target.value })}
            />
          </Field>
          <Conditions
            match={rule.match ?? DEFAULT_MATCH}
            onChange={(patch) =>
              routeAt(index, { match: mergeMatch(rule.match, patch) })
            }
            options={options}
            afterClassification={false}
          />
          <div className="filters">
            <Field
              label={text("Primary model profile", "إعداد النموذج الأساسي")}
            >
              <select
                value={rule.profile_id}
                onChange={(e) => routeAt(index, { profile_id: e.target.value })}
              >
                {profiles.map((profile) => (
                  <option key={profile.id} value={profile.id}>
                    {profile.name} · {profile.model}
                  </option>
                ))}
              </select>
            </Field>
            <Field
              label={text("Fallback model profile", "إعداد النموذج البديل")}
            >
              <select
                value={rule.fallback_profile_id ?? ""}
                onChange={(e) =>
                  routeAt(index, {
                    fallback_profile_id: e.target.value || null,
                  })
                }
              >
                <option value="">
                  {text("No additional provider", "دون مزود إضافي")}
                </option>
                {profiles
                  .filter((profile) => profile.id !== rule.profile_id)
                  .map((profile) => (
                    <option key={profile.id} value={profile.id}>
                      {profile.name}
                    </option>
                  ))}
              </select>
            </Field>
          </div>
          <div className="actions">
            <button
              type="button"
              disabled={!index}
              onClick={() => move("routing", index)}
            >
              {text("Move earlier", "تقديم القاعدة")}
            </button>
            <button
              type="button"
              onClick={() =>
                onChange({
                  ...document,
                  routing: routes.filter((_, i) => i !== index),
                })
              }
            >
              {t("remove")}
            </button>
          </div>
        </article>
      ))}
      <h3>
        {text(
          "Review and automatic approval rules",
          "قواعد المراجعة والاعتماد الآلي",
        )}
      </h3>
      <p>
        {text(
          "A matching manual rule always wins. Otherwise the first eligible automatic rule wins; unmatched or provider-fallback requests stay in human review.",
          "أي قاعدة مراجعة بشرية مطابقة تتغلب على الاعتماد الآلي. وإلا تُستخدم أول قاعدة آلية مستوفية؛ تبقى الطلبات غير المطابقة أو الناتجة عن فشل المزود للمراجعة.",
        )}
      </p>
      <button
        type="button"
        disabled={reviews.length >= 30}
        onClick={() =>
          onChange({
            ...document,
            review: [
              ...reviews,
              {
                id: "review-" + crypto.randomUUID(),
                name: "New review rule",
                action: "manual",
                match: { ...DEFAULT_MATCH },
                min_confidence: 0.95,
                allowed_modes: ["llm"],
                profile_ids: [],
                destination_id: null,
                destination_revision: null,
              },
            ],
          })
        }
      >
        {text("Add review rule", "إضافة قاعدة مراجعة")}
      </button>
      {reviews.map((rule, index) => (
        <article className="proposal stack" key={rule.id}>
          <div className="filters">
            <Field label={text("Review rule name", "اسم قاعدة المراجعة")}>
              <input
                required
                maxLength={120}
                value={rule.name}
                onChange={(e) => reviewAt(index, { name: e.target.value })}
              />
            </Field>
            <Field label={text("Decision", "القرار")}>
              <select
                value={rule.action}
                onChange={(e) =>
                  reviewAt(index, {
                    action: e.target.value,
                    destination_id: null,
                    destination_revision: null,
                  })
                }
              >
                <option value="manual">
                  {text("Require human review", "مراجعة بشرية")}
                </option>
                <option value="auto_approve">
                  {text("Automatically approve", "اعتماد تلقائي")}
                </option>
              </select>
            </Field>
          </div>
          <Conditions
            match={rule.match ?? DEFAULT_MATCH}
            onChange={(patch) =>
              reviewAt(index, { match: mergeMatch(rule.match, patch) })
            }
            options={options}
            afterClassification
          />
          {rule.action === "auto_approve" && (
            <>
              <p>
                {text(
                  "Choose explicit categories and priorities. Confidence alone never authorizes approval.",
                  "حدد الفئات والأولويات صراحة؛ الثقة وحدها لا تسمح بالاعتماد.",
                )}
              </p>
              <div className="filters">
                <Field label={text("Minimum confidence", "الحد الأدنى للثقة")}>
                  <input
                    type="number"
                    min={0.5}
                    max={1}
                    step={0.01}
                    value={rule.min_confidence ?? 0.95}
                    onChange={(e) =>
                      reviewAt(index, {
                        min_confidence: Number(e.target.value),
                      })
                    }
                  />
                </Field>
                <Field
                  label={text(
                    "Allowed classifier modes",
                    "أنماط التصنيف المسموحة",
                  )}
                >
                  <select
                    multiple
                    value={rule.allowed_modes ?? ["llm"]}
                    onChange={(e) =>
                      reviewAt(index, {
                        allowed_modes: Array.from(
                          e.target.selectedOptions,
                          (option) => option.value,
                        ),
                      })
                    }
                  >
                    <option value="llm">AI</option>
                    <option value="rules">
                      {text(
                        "Explicit deterministic rules",
                        "القواعد المحددة صراحة",
                      )}
                    </option>
                  </select>
                </Field>
                <Field
                  label={text(
                    "Restrict to model profiles (none means all)",
                    "تقييد النماذج؛ عدم الاختيار يعني الكل",
                  )}
                >
                  <select
                    multiple
                    value={rule.profile_ids ?? []}
                    onChange={(e) =>
                      reviewAt(index, {
                        profile_ids: Array.from(
                          e.target.selectedOptions,
                          (option) => option.value,
                        ),
                      })
                    }
                  >
                    {profiles.map((profile) => (
                      <option key={profile.id} value={profile.id}>
                        {profile.name}
                      </option>
                    ))}
                  </select>
                </Field>
                <Field
                  label={text(
                    "Automatic delivery destination",
                    "وجهة التسليم الآلي",
                  )}
                >
                  <select
                    value={rule.destination_id ?? ""}
                    onChange={(e) => {
                      const dest = options?.destinations.find(
                        (d) => d.id === e.target.value,
                      );
                      reviewAt(index, {
                        destination_id: dest?.id ?? null,
                        destination_revision: dest?.revision ?? null,
                      });
                    }}
                  >
                    <option value="">{t("internal")}</option>
                    {options?.destinations.map((destination) => (
                      <option key={destination.id} value={destination.id}>
                        {destination.name}
                        {destination.ready
                          ? ""
                          : " · " + text("needs setup", "تحتاج إعداداً")}
                      </option>
                    ))}
                  </select>
                </Field>
              </div>
            </>
          )}
          <div className="actions">
            <button
              type="button"
              disabled={!index}
              onClick={() => move("review", index)}
            >
              {text("Move earlier", "تقديم القاعدة")}
            </button>
            <button
              type="button"
              onClick={() =>
                onChange({
                  ...document,
                  review: reviews.filter((_, i) => i !== index),
                })
              }
            >
              {t("remove")}
            </button>
          </div>
        </article>
      ))}
    </div>
  );
}
