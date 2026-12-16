# G06 — Additional Providers & AI Integration Acceptance

**Checkpoint baseline:** `d56ab4cc46478b50a2e72deab148842c41497191`  
**Previous checkpoint tag:** `roadmap-v3-g05-automation-blockers-2026-12-16`  
**Review date:** 2026-12-16  
**Scope:** T21 Google Trends Alpha, T22 Microsoft Ads, T25 Groq AI, T26 Cloudflare Workers AI. G07 is not started.

## Result

**G06: 6/10 acceptance gates PASS (60%).** A01–A04 remain blocked because provider entitlement/account evidence is unavailable. A05–A10 pass using existing G02 LIVE evidence, current implementation review, and this checkpoint's scoped documentation/diff checks. No AI request, Fetch, account registration, campaign, billing change, workspace switch, deployment, or branch push was performed.

**Roadmap task totals:** 22/38 tasks PASS after T25 and T26 are accepted. T21 and T22 remain `BLOCKED_EXTERNAL`; T23 remains `BLOCKED_OWNER_INPUT`; T12 remains independently `BLOCKED_EXTERNAL`. The total was computed from all 38 task rows in the tracker (20 PASS at baseline + 2).

## Workspace and evidence scope

The configured local target remains `F:\TrendScout\data\T10-SYNTHETIC-2026-12-15\TargetWorkspace`, manifest ID `c96bc9af2bf6465aa06587c183bb7859`, matching the G02/G03/G04 target. Its current indexed generation is `6a5bfad98c3f45808867a26a5f0bc9ad` with 26,613 indexed entries. The read-only inspection found 13 AI job records; the selected G02 evidence records have matching indexed SHA-256 digests and the same workspace ID. Existing uncommitted generations were left untouched. No workspace data was written in G06.

Product Ideas count is 0. This is the valid current business state: empty valid provider recommendations and invalid/deferred jobs do not create ideas. No fixture was counted as LIVE acceptance and no AI call was made to force a Product Idea.

Targeted credential-presence inspection only (values withheld): Groq and Cloudflare configuration names were present in the repository `.env`; all seven Microsoft Ads OAuth/developer-token/customer/account/location variables required by the adapter were missing. Google Trends Alpha is invite/account scoped; no Alpha credential or accessible tester documentation was evidenced. The full environment was not inspected.

## Acceptance gates

| Gate | Status | Evidence and limits |
|---|---|---|
| A01 — Alpha access, scope, quota, terms | BLOCKED_EXTERNAL | Official public documentation describes a limited Alpha tester program and relative-interest API, but does not publish tester-specific quota or full restricted terms. No accepted invitation or access to the invited account's restricted docs was evidenced. Owner registration was not repeated. Exact blocker: the existing account's tester acceptance/invitation and associated private docs cannot be verified from available local access. |
| A02 — Alpha LIVE persistence/readback | BLOCKED_EXTERNAL | Depends on A01 and an authorized API credential/contract. No call or persistence can be performed until official account access and scope are established. |
| A03 — Microsoft Ads entitlement/quota | BLOCKED_EXTERNAL | The adapter requires seven credentials/identifiers; all are missing. Therefore account entitlement, OAuth consent, production developer token, customer/account permissions, and account-specific quota/billing state cannot be read. No account or billing setup was initiated. |
| A04 — Microsoft Ads LIVE persistence | BLOCKED_EXTERNAL | Depends on A03. No live request was made. Existing adapter contract is US location, English language, `OwnedAndOperatedOnly` Search Network, and monthly search-count estimates; this is not all-network search volume. |
| A05 — Groq provider integration | PASS | Reused G02 persisted LIVE Groq completion `ai_d105e14026404652be805ee05fd97ef3`: `COMPLETED`, empty valid recommendation list, provider lineage `GroqCloud` / `openai/gpt-oss-20b`, `PUBLIC_DATA` policy v2, prompt v16, same workspace ID and indexed hash. A separate G02 classification completion through Groq is documented in the G02 report. No Product Idea was expected from an empty list. |
| A06 — Groq policy/failure/quota handling | PASS | Reused G02 `PUBLIC_DATA` transfer audit and bounded field projection; private/raw/unrelated data remain denied by `Backend/app/sources/ai_transfer_policy.py`. Reused the recorded Groq 413/TPM failure, deferred/fallback history, provider diagnostics, bounded completion-token adjustment, invalid-output rejection, bounded correction/failover evidence and focused provider/policy/runtime regression from G02. No invalid output was treated as success. Groq documents account-specific RPM/RPD/TPM/TPD limits and response headers; the code does not claim a fixed account limit. |
| A07 — Cloudflare provider integration | PASS | Reused indexed LIVE completion `ai_ad49384643b34c2ab5782524ac2e7db4`: `COMPLETED`, valid empty recommendation list, `Cloudflare Workers AI` / `@cf/openai/gpt-oss-20b` lineage, current workspace ID and indexed hash. This corrects an earlier G02 provider-attribution sentence, now fixed in that report. |
| A08 — Cloudflare policy/failure handling | PASS | Reused G02 persisted Cloudflare `INVALID_OUTPUT` jobs (`ai_668901…`, `ai_3e2fb…`) and Groq-to-Cloudflare fallback/timeout `DEFERRED` history (`ai_2ed7…`). Invalid output and timeout are recorded as failures, not provider success. Current adapter uses a 60-second timeout, bounded model allowlist, safe diagnostics, and explicit access-denied/rate-limit/error handling. |
| A09 — Provider lineage and isolation | PASS | Selected Groq/Cloudflare records' hashes matched the current index; their embedded workspace IDs matched manifest ID `c96bc9af2bf6465aa06587c183bb7859`; provider/model, prompt, policy version, source/evidence scope and job outcome were retained. AI transfer uses source-specific projected fields and fails closed for private/unapproved sources. The transfer-policy document was corrected to match the existing Google `PUBLIC_DATA` registry and G02 approval; legacy Google SERP remains denied. |
| A10 — Regression, report and checkpoint | PASS | G02 focused provider/AI/policy/runtime evidence was reused because the provider implementation has not changed since that evidence. No tests were rerun without implementation changes, and no full regression was run. G06 report/tracker updated, G02 lineage statement corrected, policy matrix reconciled, diff checked, and checkpoint tag published without pushing the branch. |

## Provider findings

### T21 — Google Trends Alpha

The official [Google Trends API overview](https://developers.google.com/search/apis/trends) describes an Alpha API for limited testers, with up to five years of trend history, daily/weekly/monthly/yearly aggregation, geographical breakdown, and consistently scaled search-interest values. Those values are relative interest, not absolute search volume. Google's [Alpha access troubleshooting](https://developers.google.com/search/apis/trends/help/cant-access-docs) says accepted testers must use the exact Google account invited to the restricted API documentation. Public documentation does not provide the restricted API's account-specific quota, complete terms, or credentials needed to verify this owner's previously registered request.

No new registration, undocumented endpoint, scraping, or API call was attempted. The specific remaining owner-side evidence is whether the existing registration was accepted and which account received the invitation; if accepted, access to the official restricted docs under that invited account is needed to verify scope, quota and terms. Until then A01/A02 and T21 remain blocked.

### T22 — Microsoft Ads

Official [Keyword Ideas and Traffic Estimates documentation](https://learn.microsoft.com/en-us/advertising/guides/keyword-ideas-traffic-estimates) and the [Ad Insight reference](https://learn.microsoft.com/en-us/advertising/ad-insight-service/ad-insight-service-reference?view=bingads-13) describe seeded keyword ideas and estimated monthly search counts. The API supports language, location and network scope. Current adapter settings use US, English and `OwnedAndOperatedOnly`; the count is a Microsoft Ads planning estimate for the configured network, not general web search volume. The documented `GetKeywordIdeas` request uses OAuth user consent plus a production Developer Token; service throttles are account-specific and exact rates can be returned as `CallRateExceeded`. See Microsoft's [OAuth requirements](https://learn.microsoft.com/en-us/advertising/guides/authentication-oauth-identity-platform) and [service protocol/throttling](https://learn.microsoft.com/en-us/advertising/guides/services-protocol?view=bingads-13).

Because the seven adapter credential fields are absent, entitlement, OAuth, production token, permissions, live quota, and account billing constraints could not be established. No campaign or live API call was made. The blocker is the missing existing-account credential/authorization evidence, not a need for the owner to create a new account.

### T25/T26 — Existing AI provider integrations

The current provider adapters retain fixed provider URLs and model allowlists, bounded request timeouts, safe error diagnostics, provider usage/generation lineage, and explicit timeout, 401/403, 429, invalid-output and unavailable handling. Runtime reserves estimated input/schema usage before selecting output tokens and caps work using observed Groq rate diagnostics. The existing G02 job records prove persisted completions for both providers and retain policy/prompt/source lineage. G02 invalid outputs and deferred jobs remain diagnostic failures; they are not promoted to success.

The runtime registry permits only an owner-approved, minimized Google `PUBLIC_DATA` projection and Wikimedia Pageviews fields under their source contracts. `STRICT_PRIVATE`, raw provider payloads, credentials, unrelated user context, legacy Google SERP, and unapproved sources remain denied. This policy is not an environment-variable opt-in. `AI_SOURCE_POLICY_MATRIX.md` had stale text claiming all Google transfer was denied; it now matches the central registry and G02 evidence.

Provider documentation was reviewed on 2026-12-16: [Groq data use](https://console.groq.com/docs/your-data) says inference inputs/outputs are not retained by default, with limited reliability/abuse monitoring exceptions and configurable zero-data-retention controls; [Groq rate limits](https://console.groq.com/docs/rate-limits) are organization-specific and expose limits through account settings/response headers. [Cloudflare Workers AI data usage](https://developers.cloudflare.com/workers-ai/platform/data-usage/) states standard inference customer content is processed only as needed and not used for model training, subject to stated exceptions. Its [limits](https://developers.cloudflare.com/workers-ai/platform/limits/) and [pricing](https://developers.cloudflare.com/workers-ai/platform/pricing/) are account/model/plan-dependent and can change. No new account setting, billing control or provider usage was changed.

## Focused verification and checkpoint

G02's existing focused evidence remains applicable because no AI provider implementation changed: backend contract/provider/runtime/policy/scope tests and frontend collection/product acceptance tests passed at their documented checkpoints. T25/T26 acceptance reused that evidence and current filesystem/index readback; no test or full regression was rerun. Current changed files pass `git diff --check`.

The task tracker contains 38 task rows. At baseline 20 were PASS; G06 adds T25 and T26, for **22/38 PASS**. T21/T22 remain `BLOCKED_EXTERNAL`, while T23, T12 and earlier independent blocked work retain their own statuses. G06 gate progress is independently **6/10**; it does not imply T21/T22 acceptance.

`Documents/DEMO_ACCEPTANCE.md` is owner-modified and remains untouched and unstaged. No workspace record, generation, credential, or fixture was added to the checkpoint. G07 is not started.
