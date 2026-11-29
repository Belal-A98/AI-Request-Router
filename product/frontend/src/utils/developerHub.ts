/** Client-side developer hub helpers: snippet builders and RFC 2104 HMAC-SHA-256 utilities. */

export type SnippetScenario = "standard" | "mapped" | "signed";
export type SnippetLanguage = "curl" | "python" | "node";
export type SignatureMode = "inbound" | "outbound";

const SHA256_K = new Uint32Array([
  0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1,
  0x923f82a4, 0xab1c5ed5, 0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3,
  0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174, 0xe49b69c1, 0xefbe4786,
  0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
  0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147,
  0x06ca6351, 0x14292967, 0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13,
  0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85, 0xa2bfe8a1, 0xa81a664b,
  0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
  0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a,
  0x5b9cca4f, 0x682e6ff3, 0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208,
  0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2,
]);

function sha256BytesFallback(data: Uint8Array): Uint8Array {
  const bitLen = data.length * 8;
  const paddedLen = Math.ceil((data.length + 9) / 64) * 64;
  const padded = new Uint8Array(paddedLen);
  padded.set(data);
  padded[data.length] = 0x80;
  const view = new DataView(padded.buffer);
  view.setUint32(paddedLen - 8, Math.floor(bitLen / 0x100000000), false);
  view.setUint32(paddedLen - 4, bitLen >>> 0, false);

  const hash = new Uint32Array([
    0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a, 0x510e527f, 0x9b05688c,
    0x1f83d9ab, 0x5be0cd19,
  ]);
  const w = new Uint32Array(64);
  const rotr = (v: number, n: number) => (v >>> n) | (v << (32 - n));

  for (let offset = 0; offset < paddedLen; offset += 64) {
    for (let i = 0; i < 16; i++) w[i] = view.getUint32(offset + i * 4, false);
    for (let i = 16; i < 64; i++) {
      const s0 = rotr(w[i - 15], 7) ^ rotr(w[i - 15], 18) ^ (w[i - 15] >>> 3);
      const s1 = rotr(w[i - 2], 17) ^ rotr(w[i - 2], 19) ^ (w[i - 2] >>> 10);
      w[i] = (w[i - 16] + s0 + w[i - 7] + s1) >>> 0;
    }
    let [a, b, c, d, e, f, g, h] = hash;
    for (let i = 0; i < 64; i++) {
      const S1 = rotr(e, 6) ^ rotr(e, 11) ^ rotr(e, 25);
      const ch = (e & f) ^ (~e & g);
      const temp1 = (h + S1 + ch + SHA256_K[i] + w[i]) >>> 0;
      const S0 = rotr(a, 2) ^ rotr(a, 13) ^ rotr(a, 22);
      const maj = (a & b) ^ (a & c) ^ (b & c);
      const temp2 = (S0 + maj) >>> 0;
      h = g;
      g = f;
      f = e;
      e = (d + temp1) >>> 0;
      d = c;
      c = b;
      b = a;
      a = (temp1 + temp2) >>> 0;
    }
    hash[0] = (hash[0] + a) >>> 0;
    hash[1] = (hash[1] + b) >>> 0;
    hash[2] = (hash[2] + c) >>> 0;
    hash[3] = (hash[3] + d) >>> 0;
    hash[4] = (hash[4] + e) >>> 0;
    hash[5] = (hash[5] + f) >>> 0;
    hash[6] = (hash[6] + g) >>> 0;
    hash[7] = (hash[7] + h) >>> 0;
  }

  const out = new Uint8Array(32);
  const outView = new DataView(out.buffer);
  for (let i = 0; i < 8; i++) outView.setUint32(i * 4, hash[i], false);
  return out;
}

function hmacSha256HexFallback(secretBytes: Uint8Array, messageBytes: Uint8Array): string {
  const keyBlock = new Uint8Array(64);
  if (secretBytes.length > 64) {
    keyBlock.set(sha256BytesFallback(secretBytes));
  } else {
    keyBlock.set(secretBytes);
  }
  const inner = new Uint8Array(64 + messageBytes.length);
  const outer = new Uint8Array(64 + 32);
  for (let i = 0; i < 64; i++) {
    inner[i] = keyBlock[i] ^ 0x36;
    outer[i] = keyBlock[i] ^ 0x5c;
  }
  inner.set(messageBytes, 64);
  outer.set(sha256BytesFallback(inner), 64);
  return toHex(sha256BytesFallback(outer));
}

function toHex(bytes: Uint8Array): string {
  return Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("");
}

export async function computeHmacSha256Hex(
  secret: string,
  preimage: string,
): Promise<string> {
  const enc = new TextEncoder();
  const secretBytes = enc.encode(secret);
  const messageBytes = enc.encode(preimage);
  const subtle = globalThis.crypto?.subtle;
  if (subtle && secretBytes.length > 0) {
    const key = await subtle.importKey(
      "raw",
      secretBytes,
      { name: "HMAC", hash: "SHA-256" },
      false,
      ["sign"],
    );
    const sig = await subtle.sign("HMAC", key, messageBytes);
    return toHex(new Uint8Array(sig));
  }
  return hmacSha256HexFallback(secretBytes, messageBytes);
}

export function buildCanonicalPreimage(params: {
  mode: SignatureMode;
  timestamp: string;
  nonce: string;
  deliveryId: string;
  rawBody: string;
}): string {
  const token =
    params.mode === "inbound"
      ? params.nonce.trim()
      : params.deliveryId.trim();
  return `${params.timestamp.trim()}.${token}.${params.rawBody}`;
}

export function generateNonce(length = 24): string {
  const alphabet =
    "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_-";
  const bytes = new Uint8Array(length);
  if (globalThis.crypto?.getRandomValues) {
    globalThis.crypto.getRandomValues(bytes);
  } else {
    for (let i = 0; i < length; i++) bytes[i] = (i * 37 + 13) & 0xff;
  }
  return Array.from(bytes, (b) => alphabet[b % alphabet.length]).join("");
}

const DISALLOWED_SEGMENTS = new Set(["__proto__", "constructor", "prototype"]);

function assignNestedPath(
  root: Record<string, unknown>,
  dotPath: string,
  leafValue: string,
) {
  const parts = dotPath
    .split(".")
    .map((p) => p.trim())
    .filter(Boolean);
  if (!parts.length || parts.length > 3) return;
  if (parts.some((p) => p.startsWith("__") || DISALLOWED_SEGMENTS.has(p))) return;
  let cursor = root;
  for (let i = 0; i < parts.length - 1; i++) {
    const segment = parts[i];
    const existing = cursor[segment];
    if (
      existing === null ||
      typeof existing !== "object" ||
      Array.isArray(existing)
    ) {
      cursor[segment] = {};
    }
    cursor = cursor[segment] as Record<string, unknown>;
  }
  cursor[parts[parts.length - 1]] = leafValue;
}

export function buildSamplePayload(
  scenario: SnippetScenario,
  mapping?: Record<string, string>,
): Record<string, unknown> {
  const defaults = {
    external_id: "req-2026-1004",
    subject: "Invoice inquiry for order #8421",
    message:
      "Customer requests an updated PDF receipt and billing confirmation for PO #8421.",
  };
  if (scenario !== "mapped") return defaults;
  const payload: Record<string, unknown> = {};
  assignNestedPath(
    payload,
    mapping?.external_id?.trim() || "external_id",
    defaults.external_id,
  );
  assignNestedPath(
    payload,
    mapping?.subject?.trim() || "subject",
    defaults.subject,
  );
  assignNestedPath(
    payload,
    mapping?.message?.trim() || "message",
    defaults.message,
  );
  return payload;
}

export function safeSourcePathSegment(sourceId: string): string {
  const clean = sourceId.trim();
  return /^[A-Za-z][A-Za-z0-9_-]{0,49}$/.test(clean) ? clean : "default";
}

function normalizedOrigin(baseUrl: string): string {
  const trimmed = baseUrl.trim().replace(/\/+$/, "");
  return trimmed || "https://router.example.com";
}

function escapeSingleQuotedBash(raw: string): string {
  return raw.replace(/'/g, "'\"'\"'");
}

export function buildDeveloperSnippet(opts: {
  scenario: SnippetScenario;
  language: SnippetLanguage;
  baseUrl: string;
  sourceId: string;
  idempotencyKey: string;
  payloadJson: string;
}): string {
  const origin = normalizedOrigin(opts.baseUrl);
  const srcId = safeSourcePathSegment(opts.sourceId);
  const idem = opts.idempotencyKey.trim();
  const body = opts.payloadJson.trim() || "{}";

  if (opts.scenario === "signed") {
    const endpoint = `${origin}/api/v1/webhooks/${srcId}`;
    if (opts.language === "curl") {
      return [
        `TIMESTAMP=$(date +%s)`,
        `NONCE="whnonce_$(openssl rand -hex 12)"`,
        `BODY='${escapeSingleQuotedBash(body)}'`,
        `SIG=$(printf '%s.%s.%s' "$TIMESTAMP" "$NONCE" "$BODY" | openssl dgst -sha256 -hmac "$AIRR_WEBHOOK_SECRET" -hex | awk '{print "sha256="$NF}')`,
        ``,
        `curl -sS -X POST "${endpoint}" \\`,
        `  -H "Content-Type: application/json" \\`,
        `  -H "X-Timestamp: $TIMESTAMP" \\`,
        `  -H "X-Nonce: $NONCE" \\`,
        `  -H "X-Signature: $SIG" \\`,
        ...(idem ? [`  -H "Idempotency-Key: ${idem}" \\`] : []),
        `  -d "$BODY"`,
      ].join("\n");
    }
    if (opts.language === "python") {
      return [
        `import hashlib, hmac, json, os, secrets, time, urllib.request`,
        ``,
        `body = json.dumps(${body}, separators=(",", ":"))`,
        `timestamp = str(int(time.time()))`,
        `nonce = secrets.token_urlsafe(18)`,
        `secret = os.environ["AIRR_WEBHOOK_SECRET"].encode("utf-8")`,
        `preimage = f"{timestamp}.{nonce}.{body}".encode("utf-8")`,
        `sig = "sha256=" + hmac.new(secret, preimage, hashlib.sha256).hexdigest()`,
        ``,
        `req = urllib.request.Request(`,
        `    "${endpoint}",`,
        `    data=body.encode("utf-8"),`,
        `    method="POST",`,
        `    headers={`,
        `        "Content-Type": "application/json",`,
        `        "X-Timestamp": timestamp,`,
        `        "X-Nonce": nonce,`,
        `        "X-Signature": sig,`,
        ...(idem ? [`        "Idempotency-Key": ${JSON.stringify(idem)},`] : []),
        `    },`,
        `)`,
        `with urllib.request.urlopen(req, timeout=10) as res:`,
        `    print(res.status, res.read().decode("utf-8"))`,
      ].join("\n");
    }
    return [
      `import crypto from "node:crypto";`,
      ``,
      `const body = JSON.stringify(${body});`,
      `const timestamp = Math.floor(Date.now() / 1000).toString();`,
      `const nonce = crypto.randomBytes(18).toString("base64url");`,
      `const secret = process.env.AIRR_WEBHOOK_SECRET ?? "";`,
      `const sig = "sha256=" + crypto`,
      `  .createHmac("sha256", secret)`,
      `  .update(\`\${timestamp}.\${nonce}.\${body}\`)`,
      `  .digest("hex");`,
      ``,
      `const res = await fetch("${endpoint}", {`,
      `  method: "POST",`,
      `  headers: {`,
      `    "Content-Type": "application/json",`,
      `    "X-Timestamp": timestamp,`,
      `    "X-Nonce": nonce,`,
      `    "X-Signature": sig,`,
      ...(idem ? [`    "Idempotency-Key": ${JSON.stringify(idem)},`] : []),
      `  },`,
      `  body,`,
      `});`,
      `console.log(res.status, await res.json());`,
    ].join("\n");
  }

  const endpoint =
    opts.scenario === "mapped"
      ? `${origin}/api/v1/requests/mapped`
      : `${origin}/api/v1/requests`;

  if (opts.language === "curl") {
    return [
      `curl -sS -X POST "${endpoint}" \\`,
      `  -H "Content-Type: application/json" \\`,
      `  -H "X-Source-Key: $AIRR_SOURCE_KEY" \\`,
      ...(idem ? [`  -H "Idempotency-Key: ${idem}" \\`] : []),
      `  -d '${escapeSingleQuotedBash(body)}'`,
    ].join("\n");
  }
  if (opts.language === "python") {
    return [
      `import json, os, urllib.request`,
      ``,
      `payload = json.dumps(${body}).encode("utf-8")`,
      `req = urllib.request.Request(`,
      `    "${endpoint}",`,
      `    data=payload,`,
      `    method="POST",`,
      `    headers={`,
      `        "Content-Type": "application/json",`,
      `        "X-Source-Key": os.environ["AIRR_SOURCE_KEY"],`,
      ...(idem ? [`        "Idempotency-Key": ${JSON.stringify(idem)},`] : []),
      `    },`,
      `)`,
      `with urllib.request.urlopen(req, timeout=10) as res:`,
      `    print(res.status, res.read().decode("utf-8"))`,
    ].join("\n");
  }
  return [
    `const res = await fetch("${endpoint}", {`,
    `  method: "POST",`,
    `  headers: {`,
    `    "Content-Type": "application/json",`,
    `    "X-Source-Key": process.env.AIRR_SOURCE_KEY ?? "",`,
    ...(idem ? [`    "Idempotency-Key": ${JSON.stringify(idem)},`] : []),
    `  },`,
    `  body: JSON.stringify(${body}),`,
    `});`,
    `console.log(res.status, await res.json());`,
  ].join("\n");
}
