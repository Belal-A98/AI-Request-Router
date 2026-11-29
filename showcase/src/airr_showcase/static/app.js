const $ = (selector) => document.querySelector(selector);
let csrf = "",
  policy = null,
  policyDirty = false,
  previewed = false,
  offset = 0,
  total = 0;
const busy = new WeakSet();
const labels = {
  PENDING_REVIEW: "Awaiting review",
  COMPLETED: "Completed",
  REJECTED: "Rejected",
};

function element(tag, attributes = {}, ...children) {
  const node = document.createElement(tag);
  Object.assign(node, attributes);
  for (const child of children.flat())
    node.append(
      child instanceof Node ? child : document.createTextNode(String(child)),
    );
  return node;
}
function badge(value, className = "neutral") {
  return element(
    "span",
    { className: `pill ${className}` },
    labels[value] || value,
  );
}
function notice(message, error = false) {
  const node = $("#notice");
  node.textContent = message;
  node.hidden = false;
  node.classList.toggle("error", error);
}
async function api(path, body, method = "POST") {
  const options =
    body === undefined
      ? {}
      : {
          method,
          headers: { "Content-Type": "application/json", "X-CSRF-Token": csrf },
          body: JSON.stringify(body),
        };
  const response = await fetch(`/api${path}`, options);
  const data = await response.json();
  if (!response.ok) {
    if (response.status === 401 && path !== "/login") showLogin();
    throw new Error(
      typeof data.detail === "string"
        ? data.detail
        : "Check the form values and try again.",
    );
  }
  return data;
}
async function run(button, work, errorTarget) {
  if (busy.has(button)) return;
  busy.add(button);
  button.disabled = true;
  try {
    await work();
  } catch (error) {
    if (errorTarget) errorTarget.textContent = error.message;
    else notice(error.message, true);
  } finally {
    busy.delete(button);
    button.disabled =
      (button.id === "previous" && offset === 0) ||
      (button.id === "next" && offset + 10 >= total);
    policyButtons();
  }
}
function showLogin() {
  csrf = "";
  $("#workspace").hidden = true;
  $("#login-screen").hidden = false;
  for (const dialog of document.querySelectorAll("dialog[open]"))
    dialog.close();
}
async function openWorkspace() {
  $("#login-screen").hidden = true;
  $("#workspace").hidden = false;
  await Promise.all([refreshInbox(), loadPolicy()]);
}
$("#login-form").addEventListener("submit", (event) => {
  event.preventDefault();
  $("#login-error").textContent = "";
  run(
    event.submitter,
    async () => {
      const result = await api("/login", { password: $("#password").value });
      csrf = result.csrf;
      $("#password").value = "";
      await openWorkspace();
    },
    $("#login-error"),
  );
});
$("#logout").addEventListener("click", (event) =>
  run(event.currentTarget, async () => {
    await api("/logout", {});
    showLogin();
  }),
);

async function refreshInbox() {
  const params = new URLSearchParams({ limit: "10", offset: String(offset) });
  if ($("#status-filter").value) params.set("state", $("#status-filter").value);
  const [metrics, listing] = await Promise.all([
    api("/overview"),
    api(`/requests?${params}`),
  ]);
  for (const [name, key] of [
    ["total", "TOTAL"],
    ["pending", "PENDING_REVIEW"],
    ["completed", "COMPLETED"],
    ["rejected", "REJECTED"],
  ])
    $("#stat-" + name).textContent = metrics[key] || 0;
  const rows = $("#request-rows");
  rows.replaceChildren();
  total = listing.total;
  for (const row of listing.items) {
    const view = element(
      "button",
      {
        className: "view-button",
        type: "button",
        ariaLabel: `Inspect ${row.subject}`,
      },
      "View →",
    );
    view.addEventListener("click", () => run(view, () => inspect(row.id)));
    rows.append(
      element(
        "tr",
        {},
        element(
          "td",
          {},
          element("strong", {}, row.subject),
          element("small", { className: "row-meta" }, row.external_id),
        ),
        element("td", {}, badge(row.category)),
        element(
          "td",
          {},
          badge(row.priority, row.priority === "high" ? "warning" : "neutral"),
        ),
        element(
          "td",
          {},
          badge(
            row.state,
            row.state === "COMPLETED"
              ? "success"
              : row.state === "REJECTED"
                ? "danger"
                : "warning",
          ),
        ),
        element("td", { className: "muted" }, row.approval_mode || "—"),
        element("td", {}, view),
      ),
    );
  }
  $("#empty-state").hidden = listing.items.length !== 0;
  $("#result-count").textContent = `${total} request${total === 1 ? "" : "s"}`;
  $("#page-count").textContent = total
    ? `${offset + 1}–${offset + listing.items.length} of ${total}`
    : "0 requests";
  $("#previous").disabled = offset === 0;
  $("#next").disabled = offset + 10 >= total;
}
$("#refresh").addEventListener("click", (event) =>
  run(event.currentTarget, refreshInbox),
);
$("#status-filter").addEventListener("change", async () => {
  offset = 0;
  try {
    await refreshInbox();
  } catch (e) {
    notice(e.message, true);
  }
});
for (const [id, delta] of [
  ["previous", -10],
  ["next", 10],
])
  $("#" + id).addEventListener("click", (event) =>
    run(event.currentTarget, async () => {
      offset = Math.max(0, offset + delta);
      await refreshInbox();
    }),
  );
$("#new-request").addEventListener("click", () => {
  $("#create-form").reset();
  $("#create-error").textContent = "";
  $("#external-id").value = `sample-${crypto.randomUUID().slice(0, 8)}`;
  $("#create-dialog").showModal();
});
for (const button of document.querySelectorAll("[data-close]"))
  button.addEventListener("click", () =>
    document.getElementById(button.dataset.close).close(),
  );
$("#create-form").addEventListener("submit", (event) => {
  event.preventDefault();
  const form = event.currentTarget;
  $("#create-error").textContent = "";
  run(
    event.submitter,
    async () => {
      const result = await api(
        "/requests",
        Object.fromEntries(new FormData(form)),
      );
      $("#create-dialog").close();
      offset = 0;
      $("#status-filter").value = "";
      await refreshInbox();
      await inspect(result.request.id);
      notice(
        result.replayed
          ? "Existing request returned. No duplicate was created."
          : "Request classified. Review the decision below.",
      );
    },
    $("#create-error"),
  );
});

async function inspect(id) {
  const row = await api(`/requests/${id}`);
  const node = $("#detail-content");
  node.replaceChildren();
  node.append(
    element("p", { className: "eyebrow" }, "REQUEST DETAIL"),
    element("h3", { className: "request-title" }, row.subject),
    badge(
      row.state,
      row.state === "COMPLETED"
        ? "success"
        : row.state === "REJECTED"
          ? "danger"
          : "warning",
    ),
    element("p", { className: "message" }, row.message),
  );
  node.append(
    element(
      "div",
      { className: "classification-card" },
      element("p", { className: "eyebrow" }, "RULES CLASSIFICATION"),
      element("h3", {}, `${row.category} · ${row.priority} priority`),
      element("p", {}, row.explanation),
      element(
        "small",
        {},
        `Illustrative rule score: ${row.score.toFixed(2)}. This is not an AI accuracy measurement.`,
      ),
    ),
  );
  if (row.approval_mode)
    node.append(
      element(
        "p",
        { className: "approval-note" },
        row.approval_mode === "policy"
          ? `Automatically approved by policy revision ${row.policy_revision}.`
          : "Approved by a human reviewer.",
      ),
    );
  if (row.delivery)
    node.append(
      element(
        "div",
        { className: "delivery-note" },
        element("strong", {}, "Delivery recorded internally"),
        element("p", {}, "No network request or external message was sent."),
        element("code", {}, row.delivery.id),
      ),
    );
  if (row.state === "PENDING_REVIEW") {
    const form = element("form", { className: "form-stack decision-form" });
    const category = element(
      "select",
      { name: "category" },
      ...["billing", "support", "sales", "other"].map((x) =>
        element("option", { value: x }, x),
      ),
    );
    const priority = element(
      "select",
      { name: "priority" },
      ...["low", "normal", "high"].map((x) =>
        element("option", { value: x }, x),
      ),
    );
    category.value = row.category;
    priority.value = row.priority;
    const reason = element("textarea", {
      name: "reason",
      required: true,
      minLength: 3,
      maxLength: 500,
      rows: 2,
    });
    const error = element("p", { role: "alert" });
    form.append(
      element("h3", {}, "Human decision"),
      element(
        "div",
        { className: "form-grid" },
        element("label", {}, "Category", category),
        element("label", {}, "Priority", priority),
      ),
      element("label", {}, "Decision reason", reason),
      element(
        "div",
        { className: "actions" },
        element(
          "button",
          {
            type: "submit",
            name: "action",
            value: "approve",
            className: "primary",
          },
          "Approve & record",
        ),
        element(
          "button",
          {
            type: "submit",
            name: "action",
            value: "reject",
            className: "danger",
          },
          "Reject request",
        ),
      ),
      error,
    );
    form.addEventListener("submit", (event) => {
      event.preventDefault();
      const action = event.submitter.value;
      run(
        event.submitter,
        async () => {
          await api(`/requests/${id}/decision`, {
            expected_version: row.version,
            action,
            category: category.value,
            priority: priority.value,
            reason: reason.value,
          });
          await refreshInbox();
          await inspect(id);
          notice(
            action === "approve"
              ? "Approved and recorded in the internal outbox."
              : "Rejected. No delivery was created.",
          );
        },
        error,
      );
    });
    node.append(form);
  }
  node.append(
    element("h3", { className: "timeline-heading" }, "Request timeline"),
  );
  const timeline = element("ol", { className: "timeline" });
  for (const event of row.events)
    timeline.append(
      element(
        "li",
        {},
        element("strong", {}, event.kind.replaceAll("_", " ")),
        element("p", {}, event.detail),
        element(
          "small",
          { className: "muted" },
          new Date(event.created_at).toLocaleString(),
        ),
      ),
    );
  node.append(timeline);
  if (!$("#detail-dialog").open) $("#detail-dialog").showModal();
}

function policyButtons() {
  $("#activate-policy").disabled =
    !policy || policyDirty || !previewed || busy.has($("#activate-policy"));
  $("#pause-policy").disabled = !policy?.active || busy.has($("#pause-policy"));
}
async function loadPolicy() {
  policy = await api("/policy");
  policyDirty = false;
  previewed = false;
  $("#policy-category").value = policy.draft.categories[0];
  $("#policy-priority").value = policy.draft.priorities[0];
  $("#policy-score").value = policy.draft.minimum_score;
  $("#policy-keywords").value = policy.draft.manual_keywords.join(", ");
  $("#policy-status").textContent = policy.active
    ? `Policy revision ${policy.active_revision} active`
    : "Human review is the default";
  $("#policy-status").className =
    `pill ${policy.active ? "success" : "neutral"}`;
  $("#policy-revision").textContent =
    `Draft version ${policy.version} · ${policy.history.length} activation(s) in recent history`;
  $("#preview-result").hidden = true;
  policyButtons();
}
$("#policy-form").addEventListener("input", () => {
  policyDirty = true;
  previewed = false;
  policyButtons();
});
$("#policy-form").addEventListener("submit", (event) => {
  event.preventDefault();
  run(event.submitter, async () => {
    const document = {
      categories: [$("#policy-category").value],
      priorities: [$("#policy-priority").value],
      minimum_score: Number($("#policy-score").value),
      manual_keywords: $("#policy-keywords")
        .value.split(",")
        .map((x) => x.trim())
        .filter(Boolean),
    };
    await api("/policy", { expected_version: policy.version, document }, "PUT");
    await loadPolicy();
    notice("Draft saved. The active policy is unchanged.");
  });
});
$("#preview-form").addEventListener("submit", (event) => {
  event.preventDefault();
  run(event.submitter, async () => {
    if (policyDirty)
      throw new Error("Save your changes before previewing the draft.");
    const result = await api("/policy/preview", {
      expected_version: policy.version,
      sample: {
        subject: $("#sample-subject").value,
        message: $("#sample-message").value,
      },
    });
    const box = $("#preview-result");
    box.replaceChildren(
      element(
        "strong",
        {},
        result.decision.action === "auto_approve"
          ? "Would automatically approve"
          : "Would require human review",
      ),
      element("p", {}, result.decision.reason),
      element("small", {}, result.notice),
    );
    box.hidden = false;
    previewed = true;
    policyButtons();
  });
});
for (const [id, action] of [
  ["activate-policy", "activate"],
  ["pause-policy", "pause"],
])
  $("#" + id).addEventListener("click", (event) =>
    run(event.currentTarget, async () => {
      await api(`/policy/${action}`, { expected_version: policy.version });
      await loadPolicy();
      notice(
        action === "activate"
          ? "Policy activated for new requests."
          : "Policy paused. New requests require human review.",
      );
    }),
  );
async function activity() {
  const { items } = await api("/events");
  const node = $("#activity-list");
  node.replaceChildren();
  if (!items.length)
    node.append(
      element(
        "p",
        { className: "muted" },
        "No workflow events yet. Create a request to begin.",
      ),
    );
  for (const event of items)
    node.append(
      element(
        "article",
        { className: "activity-event" },
        element(
          "div",
          {},
          element("strong", {}, event.kind.replaceAll("_", " ")),
          element("p", { className: "muted" }, event.detail),
        ),
        element("time", {}, new Date(event.created_at).toLocaleString()),
      ),
    );
}
for (const button of document.querySelectorAll("[data-view]"))
  button.addEventListener("click", () =>
    run(button, async () => {
      const view = button.dataset.view;
      for (const section of ["inbox", "policies", "activity"])
        $("#" + section + "-view").hidden = section !== view;
      for (const nav of document.querySelectorAll("[data-view]"))
        nav.classList.toggle("active", nav === button);
      $("#breadcrumb").textContent = {
        inbox: "Request inbox",
        policies: "Approval policy",
        activity: "Activity journal",
      }[view];
      $("#notice").hidden = true;
      if (view === "inbox") await refreshInbox();
      if (view === "activity") await activity();
    }),
  );
try {
  csrf = (await api("/session")).csrf;
  await openWorkspace();
} catch (error) {
  showLogin();
}
