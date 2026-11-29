import { useState, type FormEvent } from "react";

/** Same-origin API-key intake; no credential is persisted in browser storage. */
export function SyntheticIntakePanel() {
  const [key, setKey] = useState("");
  const [externalId, setExternalId] = useState<string>(() => crypto.randomUUID());
  const [subject, setSubject] = useState("Invoice copy");
  const [message, setMessage] = useState("Please send a copy of invoice 1001.");
  const [pending, setPending] = useState(false);
  const [result, setResult] = useState<{ id?: string; error?: string }>({});

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (pending) return;
    setPending(true);
    setResult({});
    try {
      const response = await fetch("/api/v1/requests", {
        method: "POST", credentials: "omit",
        headers: { "Content-Type": "application/json", "X-Source-Key": key },
        body: JSON.stringify({external_id: externalId, subject, message}),
      });
      if (!response.ok) throw new Error(`Request was not accepted (HTTP ${response.status}). Check the source key and input.`);
      const value: unknown = await response.json();
      if (!value || typeof value !== "object" || !("request_id" in value) || typeof value.request_id !== "string") {
        throw new Error("The server returned an unexpected intake response.");
      }
      setResult({id: value.request_id});
    } catch (error) {
      setResult({error: error instanceof Error ? error.message : "Could not submit the request."});
    } finally {
      setKey("");
      setPending(false);
    }
  }

  return <section className="decision stack" aria-labelledby="test-intake-heading">
    <h3 id="test-intake-heading">Submit a test request</h3>
    <p className="muted-note">Use synthetic data and a source API key created under Sources. Submission always targets this workspace; it never uses an external snippet URL. The key is cleared after each attempt.</p>
    <form className="stack" onSubmit={submit}>
      <label>Source API key<input type="password" autoComplete="off" required maxLength={512} value={key} onChange={e=>setKey(e.target.value)}/></label>
      <label>Test external ID<input required maxLength={100} value={externalId} onChange={e=>setExternalId(e.target.value)}/></label>
      <label>Test subject<input required maxLength={200} value={subject} onChange={e=>setSubject(e.target.value)}/></label>
      <label>Test message<textarea required maxLength={6000} value={message} onChange={e=>setMessage(e.target.value)}/></label>
      <button type="submit" className="primary" disabled={pending}>{pending ? "Submitting…" : "Submit test request"}</button>
    </form>
    {result.error && <p role="alert">{result.error}</p>}
    {result.id && <p role="status">Request accepted: <a href={"/requests/"+encodeURIComponent(result.id)}>Inspect submitted request</a></p>}
  </section>;
}
