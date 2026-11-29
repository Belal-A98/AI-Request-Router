import createClient from "openapi-fetch";
import type { paths, components } from "./generated";

export type ProviderProfile = components["schemas"]["ProfileView"];
export type ProviderProfileInput = components["schemas"]["ProfileInput"];
export type PolicyDocument = components["schemas"]["PolicyDocument"];
export type PolicyMatch = components["schemas"]["Match"];
export type RoutingPolicyRule = components["schemas"]["RouteRule"];
export type ReviewPolicyRule = components["schemas"]["ReviewRule"];
export type PolicySample = components["schemas"]["Sample"];
export type PolicyView = components["schemas"]["PolicyView"];
export type PolicyPreview = components["schemas"]["PreviewView"];
export type Summary = components["schemas"]["RequestSummary"];
export type TriageSummary = components["schemas"]["RequestTriageSummary"];
export type DeliveryBrief = components["schemas"]["DeliveryBrief"];
export type Detail = components["schemas"]["RequestDetail"];
export type Destination = components["schemas"]["DestinationView"];
export type User = components["schemas"]["UserView"];
export type Source = components["schemas"]["SourceView"];
export type Context = components["schemas"]["SessionContext"];
export type AIConfig = components["schemas"]["AIConfigView"];
export type AIConfigInput = components["schemas"]["AIConfigUpdate"];
export type AIConnectionTest = components["schemas"]["AIConnectionTestResult"];
export type Category = components["schemas"]["CategoryView"];
export type CategoryOption = components["schemas"]["CategoryOption"];
export type CategoryCreateInput = components["schemas"]["CategoryCreateInput"];
export type CategoryUpdateInput = components["schemas"]["CategoryUpdateInput"];
export type DestinationSecurityInput =
  components["schemas"]["DestinationSecurityInput"];
export type DestinationPingResult =
  components["schemas"]["DestinationPingResult"];
export type SourceWebhookSecret = components["schemas"]["SourceWebhookSecret"];
export type Overview = components["schemas"]["Overview"];
export type DailyMetricPoint = components["schemas"]["DailyMetricPoint"];
export type ConnectorType = Destination["connector_type"];
export type DestinationConnectorInput =
  components["schemas"]["DestinationConnectorInput"];
export type SourceConnectorType = Source["connector_type"];
export type SourceConnectorInput =
  components["schemas"]["SourceConnectorInput"];
export class ApiError extends Error {
  constructor(
    public status: number,
    public code: string,
    public trace: string | undefined,
    message: string,
  ) {
    super(message);
  }
}
let csrf: string | null = null;
const client = createClient<paths>({
  baseUrl: window.location.origin,
  credentials: "same-origin",
});
async function toApiError(response: Response): Promise<ApiError> {
  const data = (await response
    .clone()
    .json()
    .catch(() => null)) as {
    error?: { code?: string; message?: string };
    trace_id?: string;
  } | null;
  if (response.status === 401 && csrf) {
    csrf = null;
    window.dispatchEvent(new Event("airr:unauthorized"));
  }
  if (response.status === 403 && csrf)
    window.dispatchEvent(new Event("airr:session-refresh"));
  return new ApiError(
    response.status,
    data?.error?.code ?? "HTTP_ERROR",
    data?.trace_id,
    data?.error?.message ?? `HTTP ${response.status}`,
  );
}

client.use({
  onRequest({ request }) {
    if (csrf && request.method !== "GET")
      request.headers.set("X-CSRF-Token", csrf);
    return request;
  },
  async onResponse({ response }) {
    if (!response.ok) throw await toApiError(response);
    return response;
  },
});

async function required<T>(result: { data?: T }): Promise<T> {
  if (result.data === undefined)
    throw new Error("Response did not contain the expected data");
  return result.data;
}
export const api = {
  async context() {
    const data = await required(await client.GET("/auth/context"));
    csrf = data.csrf_token;
    return data;
  },
  async login(email: string, password: string) {
    const data = await required(
      await client.POST("/auth/login", { body: { email, password } }),
    );
    csrf = data.csrf_token;
    return data;
  },
  async logout() {
    await client.POST("/auth/logout");
    csrf = null;
  },
  providerProfiles: () =>
    client.GET("/api/v1/system/provider-profiles").then(required),
  saveProviderProfile: (id: string | undefined, body: ProviderProfileInput) =>
    id
      ? client
          .PUT("/api/v1/system/provider-profiles/{profile_id}", {
            params: { path: { profile_id: id } },
            body,
          })
          .then(required)
      : client
          .POST("/api/v1/system/provider-profiles", { body })
          .then(required),
  importProviderProfile: (name: string) =>
    client
      .POST("/api/v1/system/provider-profiles/import-current", {
        body: { name },
      })
      .then(required),
  testProviderProfile: (id: string, version: number) =>
    client
      .POST("/api/v1/system/provider-profiles/{profile_id}/test", {
        params: { path: { profile_id: id } },
        body: { expected_version: version },
      })
      .then(required),
  policy: () => client.GET("/api/v1/system/automation").then(required),
  savePolicy: (version: number, document: PolicyDocument) =>
    client
      .PUT("/api/v1/system/automation/draft", {
        body: { expected_version: version, document },
      })
      .then(required),
  previewPolicy: (version: number, sample: PolicySample, live: boolean) =>
    client
      .POST("/api/v1/system/automation/preview", {
        body: { expected_version: version, sample, live },
      })
      .then(required),
  activatePolicy: (version: number) =>
    client
      .POST("/api/v1/system/automation/activate", {
        body: { expected_version: version },
      })
      .then(required),
  suspendPolicy: (version: number) =>
    client
      .POST("/api/v1/system/automation/suspend", {
        body: { expected_version: version },
      })
      .then(required),
  compilePolicy: (instructions: string) =>
    client
      .POST("/api/v1/system/automation/compile", { body: { instructions } })
      .then(required),
  overview: (query?: paths["/api/v1/overview"]["get"]["parameters"]["query"]) =>
    client.GET("/api/v1/overview", { params: { query } }).then(required),
  requests: (query: paths["/api/v1/requests"]["get"]["parameters"]["query"]) =>
    client.GET("/api/v1/requests", { params: { query } }).then(required),
  triageRequests: (
    query: paths["/api/v1/requests/triage"]["get"]["parameters"]["query"],
  ) =>
    client.GET("/api/v1/requests/triage", { params: { query } }).then(required),
  changePassword: (body: components["schemas"]["PasswordChangeInput"]) =>
    client.POST("/auth/password", { body }).then(required),
  cancelDelivery: (
    id: string,
    body: components["schemas"]["CancelDeliveryInput"],
  ) =>
    client
      .POST("/api/v1/deliveries/{delivery_id}/cancel", {
        params: { path: { delivery_id: id } },
        body,
      })
      .then(required),
  request: (id: string) =>
    client
      .GET("/api/v1/requests/{request_id}", {
        params: { path: { request_id: id } },
      })
      .then(required),
  options: () => client.GET("/api/v1/review-options").then(required),
  approve: (id: string, body: components["schemas"]["Approval"]) =>
    client.POST("/api/v1/requests/{request_id}/approve", {
      params: { path: { request_id: id } },
      body,
    }),
  reject: (id: string, body: components["schemas"]["Rejection"]) =>
    client.POST("/api/v1/requests/{request_id}/reject", {
      params: { path: { request_id: id } },
      body,
    }),
  reauth: (password: string) =>
    client.POST("/auth/reauth", { body: { password } }),
  users: () => client.GET("/api/v1/users").then(required),
  sources: () => client.GET("/api/v1/sources").then(required),
  destinations: () => client.GET("/api/v1/destinations").then(required),
  createUser: (body: components["schemas"]["NewUser"]) =>
    client.POST("/api/v1/users", { body }),
  createSource: (body: components["schemas"]["SourceCreatePayload"]) =>
    client.POST("/api/v1/sources", { body }).then(required),
  createDestination: (body: components["schemas"]["DestinationInput"]) =>
    client.POST("/api/v1/destinations", { body }),
  proof: (id: string, body: components["schemas"]["ReceiverProofPayload"]) =>
    client.POST("/api/v1/destinations/{destination_id}/receiver-proof", {
      params: { path: { destination_id: id } },
      body,
    }),
  async accountAction(
    id: string,
    version: number,
    action: "enable" | "disable" | "revoke-sessions",
  ) {
    const body = { expected_version: version };
    if (action === "enable")
      return client.POST("/api/v1/users/{user_id}/enable", {
        params: { path: { user_id: id } },
        body,
      });
    if (action === "disable")
      return client.POST("/api/v1/users/{user_id}/disable", {
        params: { path: { user_id: id } },
        body,
      });
    return client.POST("/api/v1/users/{user_id}/revoke-sessions", {
      params: { path: { user_id: id } },
      body,
    });
  },
  async sourceAction(
    id: string,
    version: number,
    action: "enable" | "disable" | "rotate",
  ) {
    const body = { expected_version: version };
    if (action === "enable")
      return client.POST("/api/v1/sources/{source_id}/enable", {
        params: { path: { source_id: id } },
        body,
      });
    if (action === "disable")
      return client.POST("/api/v1/sources/{source_id}/disable", {
        params: { path: { source_id: id } },
        body,
      });
    return client.POST("/api/v1/sources/{source_id}/rotate", {
      params: { path: { source_id: id } },
      body,
    });
  },
  async destinationAction(id: string, version: number, enabled: boolean) {
    if (enabled)
      return client.POST("/api/v1/destinations/{destination_id}/enable", {
        params: { path: { destination_id: id } },
        body: { expected_version: version },
      });
    return client.POST("/api/v1/destinations/{destination_id}/disable", {
      params: { path: { destination_id: id } },
      body: { expected_version: version },
    });
  },
  aiConfig: () => client.GET("/api/v1/system/ai-config").then(required),
  updateAiConfig: (body: components["schemas"]["AIConfigUpdate"]) =>
    client.PUT("/api/v1/system/ai-config", { body }).then(required),
  testAiConnection: (body: components["schemas"]["AIConnectionTestInput"]) =>
    client.POST("/api/v1/system/ai-config/test", { body }).then(required),
  categories: () => client.GET("/api/v1/categories").then(required),
  createCategory: (body: components["schemas"]["CategoryCreateInput"]) =>
    client.POST("/api/v1/categories", { body }).then(required),
  updateCategory: (
    id: string,
    body: components["schemas"]["CategoryUpdateInput"],
  ) =>
    client
      .PUT("/api/v1/categories/{category_id}", {
        params: { path: { category_id: id } },
        body,
      })
      .then(required),
  rotateSourceWebhookSecret: (id: string, expected_version: number) =>
    client
      .POST("/api/v1/sources/{source_id}/webhook-secret", {
        params: { path: { source_id: id } },
        body: { expected_version },
      })
      .then(required),
  clearSourceWebhookSecret: (id: string, expected_version: number) =>
    client
      .POST("/api/v1/sources/{source_id}/webhook-secret/clear", {
        params: { path: { source_id: id } },
        body: { expected_version },
      })
      .then(required),
  updateSourceConnector: (
    id: string,
    body: components["schemas"]["SourceConnectorInput"],
  ) =>
    client
      .PUT("/api/v1/sources/{source_id}/connector", {
        params: { path: { source_id: id } },
        body,
      })
      .then(required),
  updateDestinationSecurity: (
    id: string,
    body: components["schemas"]["DestinationSecurityInput"],
  ) =>
    client
      .PUT("/api/v1/destinations/{destination_id}/security", {
        params: { path: { destination_id: id } },
        body,
      })
      .then(required),
  updateDestinationConnector: (
    id: string,
    body: components["schemas"]["DestinationConnectorInput"],
  ) =>
    client
      .PUT("/api/v1/destinations/{destination_id}/connector", {
        params: { path: { destination_id: id } },
        body,
      })
      .then(required),
  pingDestination: (id: string) =>
    client
      .POST("/api/v1/destinations/{destination_id}/ping", {
        params: { path: { destination_id: id } },
      })
      .then(required),
  async exportRequestsCsv(
    query: paths["/api/v1/requests/export"]["get"]["parameters"]["query"],
  ): Promise<string> {
    const params = new URLSearchParams();
    if (query) {
      for (const [k, v] of Object.entries(query)) {
        if (v !== undefined && v !== null && v !== "") params.set(k, String(v));
      }
    }
    const qs = params.toString();
    const res = await fetch(`/api/v1/requests/export${qs ? `?${qs}` : ""}`, {
      credentials: "same-origin",
      headers: { Accept: "text/csv" },
    });
    if (!res.ok) throw await toApiError(res);
    return res.text();
  },
};

// Administrative journals have versioned JSON contracts; parse at the boundary without `any`.
export interface JournalRow {
  id: string;
  request_id?: string;
  kind?: string;
  status?: string;
  event_type?: string;
  actor_type?: string;
  created_at?: string;
  attempts?: number;
  attempts_total?: number;
  last_error_code?: string | null;
  blocked_reason?: string | null;
}
export interface DeliveryDetail {
  id: string;
  request_id: string;
  destination_id?: string | null;
  kind?: string;
  status: string;
  version: number;
  request_version: number;
  payload_sha256: string | null;
  blocked_reason?: string | null;
  attempts_total: number;
  attempts: { attempt_no: number; outcome: string | null }[];
}
export interface Health {
  build_sha: string | null;
  schema_compatible: boolean;
  alembic_version: string | null;
  workers: { type: string; last_seen_at: string; stale: boolean }[];
  backup: { status: string; stale: boolean; last_verified_at: string | null };
  retention_policy_status: string;
  flags: { llm_enabled: boolean; external_enabled: boolean };
}
export async function readJson<T>(path: string): Promise<T> {
  const response = await fetch(path, { credentials: "same-origin" });
  if (response.status === 401 && csrf) {
    csrf = null;
    window.dispatchEvent(new Event("airr:unauthorized"));
  }
  if (!response.ok)
    throw new ApiError(
      response.status,
      "HTTP_ERROR",
      undefined,
      `HTTP ${response.status}`,
    );
  return response.json() as Promise<T>;
}
export async function reconcile(
  id: string,
  body: components["schemas"]["ReconciliationInput"],
) {
  return client.POST("/api/v1/deliveries/{delivery_id}/reconcile", {
    params: { path: { delivery_id: id } },
    body,
  });
}
export async function retryClassification(
  id: string,
  version: number,
  reason: string,
) {
  return client.POST("/api/v1/requests/{request_id}/retry", {
    params: { path: { request_id: id } },
    body: { kind: "classification", expected_version: version, reason },
  });
}
