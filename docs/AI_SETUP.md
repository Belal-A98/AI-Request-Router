# Configure real AI with your own provider

The application starts in `rules` mode. Nothing is sent to a model until an administrator explicitly configures a provider and consents to processing request text.

1. In **Settings**, select LLM or hybrid classification. Supply an OpenAI-compatible API base URL, exact model ID and your own authorized API key. Public HTTPS endpoints are the normal configuration.
2. Set a daily budget, conservative per-attempt reservation, input/output costs and an accounting reference in consistent units. Quota credits are not automatically USD. The reservation must cover the prompt and bounded output; insufficient configuration blocks the call rather than bypassing the cap.
3. Confirm consent and save through reauthentication. Test with synthetic data. A successful probe is one observation, not a quality benchmark or SLA.
4. Under **AI providers & models**, import the configured profile without revealing its key or add another profile. Describe intended capabilities and model instructions. Profiles share the instance budget and require consistent accounting units.
5. Under **Review & routing policies**, route requests by source, literal phrases or length. Routing runs before category/priority exist. Configure a different fallback profile if needed. A fallback result stays subject to human review.
6. Use **Test sample with live AI** for a saved draft, inspect the result, then explicitly activate only a bounded policy you have evaluated. Text-to-policy generates an inactive proposal and may omit or misinterpret instructions; verify every rule before saving and activation.

The public `public_prompts.py` contains generic technical templates. They request the supported JSON contract and treat request text as data. Operator category/profile instructions are stored in that installation's database, not in this repository. Do not put customer guidance containing confidential data into a public example.

The public tests use synthetic keys and controlled responses. Running them does not require your provider key and does not prove a live model's accuracy. A live acceptance run must use an authorized key kept outside Git, synthetic request content and an approved budget. Publish only sanitized outcome metadata, never prompts containing private data, authorization headers or credential files.

Private-network endpoint access is an explicit operator option for a trusted gateway. Do not enable it to circumvent a rejected destination, and never bake a personal server address or gateway key into an image or example.
