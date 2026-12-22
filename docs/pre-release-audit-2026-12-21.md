# Playbyte pre-release audit — 2026-12-21

## Verdict: NOT READY

The checkout can build and the local publication and gameplay logic were exercised. Release is blocked by the Android size gate, remaining high-severity dependency findings, and missing authenticated production feed and device verification. Production contains malformed live trivia and is still serving an older CMS/API contract. No production data was changed, no migrations were added or applied to a shared database, and no artifacts were uploaded.

The follow-up below records the later blocker investigation. **The release decision remains NOT READY.**

## Issues, root causes, and fixes

- **High — Opening the app could change the current question or reset an inline game.** The launch refresh replaced the list while the feed was already usable, the UI ignored `feedRefreshing`, and overlapping requests could reorder results. `apps/mobile/src/context/AppContext.tsx`, `apps/mobile/src/screens/feed/FeedScreen.tsx`, and `apps/mobile/src/lib/{feedCache,feedPages}.ts` now render scoped cached content first, show a non-blocking refresh indicator, keep the visible card and session mounted, put fresh cards after it, and retain the prior feed on failure. Requests are coalesced and stale scope/cursor responses ignored. Regression tests cover the merge, filtering, and cache behavior.
- **High — A rejected answer could look accepted and reappear on reopen.** The offline answer store treated definitive API failures like temporary outages. `apps/mobile/src/context/AppContext.tsx`, `apps/mobile/src/lib/localResponses{,.test}.ts`, and `apps/mobile/src/screens/feed/MomentFeedPage.tsx` now scope answers to the account, preserve picks on transient failures, retry with the same idempotency key, use the returned answer on success, and undo permanent rejections. `momentAnswer{,.test}.ts` covers pending and resolved scored answers.
- **High — Concurrent poll votes could disappear from displayed totals.** Separate transactions read and replaced the same snapshot. `backend/app/modules/responses/service.py` now initializes the snapshot with an upsert and serializes changes with a row lock. `backend/tests/test_response_snapshot_pg.py` and an API run on PostgreSQL confirmed that eight concurrent accepted votes now increase the total by eight; the pre-fix API run increased it by one.
- **High — The scheduled refresh could report success and retire working content after partial publication.** Counts did not reflect all media, publication, and game-item failures. `.github/workflows/refresh-feed-content.yml`, `scripts/refresh_feed_content.py`, and `backend/scripts/content_gen/` now surface incomplete pools and failed acknowledgements, preserve previous coverage on incomplete runs, track generation runs and request outcomes, and check recent history and media. `backend/tests/test_refresh_feed_content.py` covers shortfalls, failed transitions, missing planner, partial game upsert, and bookkeeping failures. Successful rows can remain live after a partial run; the refresh is not a batch-wide database transaction.
- **High — Invalid scored cards could go live and reach the feed.** Scored validation was not enforced consistently across entry points. `backend/app/api/v1/{admin,admin_cms}.py` and `backend/app/modules/{content/publication,cms/service,feed/service}.py` enforce valid publication and reject existing malformed scored cards from retrieval. The required shape is four options with one correct answer. The production rows have not been edited.
- **High — Content-pack lookup failed against PostgreSQL.** The ORM used the generic `ARRAY` type for a PostgreSQL containment query. `backend/app/infrastructure/postgres/models.py` now uses the dialect’s type. This is an ORM mapping correction; it does not change the schema. `backend/tests/test_cms_hindi.py` also now uses valid fixture dates.
- **High — Hosted API/CMS contract does not match the checkout.** Hosted `/v1/admin/cms/session` and `/v1/admin/content/inventory` returned 404, and the legacy moments request timed out. The new scheduled flow requires the current CMS and planning APIs. Current checkout routes, role checks and publication transitions were tested locally. No deploy was authorized.
- **Critical — Registry audit flagged the CMS's pinned Next.js and transitive build tools.** `apps/admin/package.json` moves Next.js and its ESLint preset from 15.5.24 to 15.5.28. Root `package.json` and `pnpm-lock.yaml` pin the affected `cross-spawn` and `shell-quote` resolutions to patched versions. These are updates to existing dependencies, not new runtime dependencies.
- **Medium — Feed pagination and editorial transitions had gaps.** Cursor continuity, mandatory publication checks, and CMS role enforcement were tightened in `backend/app/modules/feed/service.py`, `backend/app/common/admin.py`, `backend/app/api/v1/admin_cms.py`, and `backend/app/modules/cms/editorial.py`. Feed and editorial tests exercise cursor traversal, access, review, publication validation, and audit history.
- **Medium — Resume, scoring, and result handoff could strand a session.** The shared game runner now handles restored/terminal state and the feed/host answer flow handles result handoff; tap timing fixes cover actions at round boundaries. Relevant files include `apps/mobile/src/game/session/{runner,types}.ts`, `apps/mobile/src/game/ui/GameHost.tsx`, `apps/mobile/src/screens/feed/GuessFeedPage.tsx`, and the engine files and tests noted below. No game rules, coin values, or new game types were introduced by the audit.
- **Medium — Daily Arena and Battle could show stale or misleading state.** Daily cache lacked reliable account/day isolation, failed score saves were not surfaced, and canceled matchmaking could continue updating the screen. Corrections are in `apps/mobile/src/lib/{dailyCategoryPick,dailySummaryCache,matchmakingSearch}.ts`, `apps/mobile/src/screens/daily/`, and `apps/mobile/src/screens/battle/MatchmakingScreen.tsx`. Local tests cover the cache, status and cancellation logic; real-device flows remain open.
- **Medium — Missing media or malformed trailer links could leave unusable UI.** The feed and answer components preserve text and fallback states. `apps/mobile/src/components/AnswerButton.tsx` and `MomentFeedPage.tsx`, `TrailerPlayer.tsx`, and `trailerUrl{,.test}.ts` under `apps/mobile/src/screens/feed/` cover the existing media path. Trailer support is YouTube links embedded in poll cards; there is no general in-feed upload/transcoding stack to verify or add.
- **Release gate — Android bundle is over the checked-in size limits.** The export succeeds; CI’s budget check fails on both asset bytes (6,550,625 vs 6,291,456) and font count (12 vs 9). The exported fonts include the active Hindi and Stitch weights. Neither the budget nor fonts were changed to force a pass. Resolve the packaging/typography tradeoff and rerun device typography checks.
- **Low — Incomplete quality gates.** Backend Ruff lint passes after focused cleanups, but the repository-wide Ruff formatter check found existing drift. Mobile `pnpm lint` is a placeholder and runs no rules. Neither condition is reported as a successful format/lint pass. No broad reformat was made in the shared checkout.

The working tree already contained unrelated changes. Paths above identify the audit corrections by area, not ownership of every pre-existing diff in those files.

## Card and game results

Evidence here is automated engine and supporting logic coverage unless explicitly marked as a local API exercise. It does not certify touch handling, animation, safe-area layout, or navigation on a phone.

- **Predict, Pulse, Reaction:** shared option/answer and seeded crowd paths reviewed; a Predict poll was published, fetched, voted and replayed over the local API. Concurrent votes and rejection handling have regression coverage.
- **Scored trivia/quiz cards:** both correct and incorrect local API answers and replay passed; answer-phase tests cover loading and result gating. Existing explanations/results are preserved. Production malformed records remain a concern.
- **Image-option polls and prompt images:** the local flow uploaded PNGs, attached references, returned URLs in the authenticated feed, and served the actual bytes. Read-only hosted samples for both returned `206 image/png`. Rendering and deliberate failure on a device remain open.
- **Trailer polls:** URL parsing and error/fallback logic reviewed and unit-tested. No newly published video row was found in the sampled production batch; playback on native WebView was not verified.
- **Caught-up and mixed feed:** automated coverage for filtering, deduplication, cursor pages, active-card continuity, and reset behavior. Native reopen and swipe remain open.
- **Guess and Emoji Guess:** seeded content and answer/replay conformance passed; inline glass/play, swipe lock, result and replay still need device confirmation.
- **Quiz, Fact/Fake, Math Rush, Odd One Out and Choice:** conformance and engine tests passed for their intended answer/scoring behaviors. Quiz last-answer/timer handling and shared result progression were covered locally; test the complete answer-to-result journey on device.
- **Tap and Tap/Don't Tap:** rush, grid/moles, reaction, flip, fruit and balloon variants passed their conformance suite. Late-input timing has regression coverage; touch latency and first-tap/start behavior need a device.
- **Lane Dash:** spawning, collision/scoring and engine conformance passed; controls and inline scroll behavior require a device.
- **Memory/Pair It:** seeded board, pair matching and score/conformance passed; first completion, How To and return-to-feed need device coverage.
- **Arrow Puzzle:** board, move rules and conformance passed; native fit, touch and results were not verified.
- **Spot the Difference:** pair assets, hit detection, round completion and conformance passed; image hit alignment remains a device check.
- **Word Search:** generation, selection and compact board-size tests passed; drag versus feed swipe remains open.
- **Maze:** generation, movement/variant rules and conformance passed; native pan ownership remains open.
- **Connect Dots:** connection rules and variant conformance passed; finish and drag/scroll handling remain open on device.

## Content delivery, media, and production evidence

The implementation path is the scheduled workflow → `scripts/refresh_feed_content.py` → generator/validator and CMS planning → asset upload and draft/ready/live transitions → Supabase PostgreSQL/storage → authenticated `/v1/feed` → mobile card and game selectors. The audit covered generation, lifecycle, history and partial failures in tests, and exercised publication through an authenticated local API against migrated disposable PostgreSQL. The local smoke confirmed direct poll publication, explicit quiz review/approval, prompt and answer images, returned feed content, response scoring and idempotency, and eight CMS read routes. It did not use a production provider or prove mobile delivery.

- The [latest scheduled refresh](https://github.com/BlackPrince2607/Playbyte/actions/runs/50726201445) was green even though `created=359 failed=1 retired=328`; the skipped row failed image hydration. An [earlier run](https://github.com/BlackPrince2607/Playbyte/actions/runs/50653023713) correctly failed on malformed generator JSON. The new runner's partial failure checks passed locally, not in a remote workflow run.
- A read-only Supabase check confirmed **359 newly live cards** (209 EN, 150 HI). Of 138 scored cards, **42 failed the option/correct-answer shape**. There were no exact normalized-prompt duplicates within that batch, which does not establish historical or semantic uniqueness. This was not an editorial fact check of every generated question.
- That batch had no generation batch/concept IDs, and the `generation_runs` table was empty. There were two prompt images, 18 option images and no video. Media samples and row counts prove storage, not app rendering.
- Railway health and readiness returned 200. Unauthenticated `/v1/feed` correctly returned 401. An authenticated hosted fetch against the current contract and a device session were unavailable. **Fresh production content was confirmed in the database, not confirmed in the mobile app.**

## Previous APK and Stitch

Reviewed changes around Android 1.0.8/1.0.9, feed/auth session restore, the force-update flow and FCM setup. The cold-open reshuffle, optimistic answer rejection, inline terminal-state and Daily/Battle failures have checkout fixes and local regression coverage. Prior reports about a stuck splash, Google sign-in or expired sessions, notification delivery, and device-specific layout/gestures remain candidates for retest, not verified fixes on an installed build. See [Google auth setup](runbooks/google-auth-setup.md) and the [inline feed device checklist](runbooks/inline-board-feed-e2e.md).

Compared the affected feed and game cards and Daily Arena structures with [Stitch's screen map](design/stitch/SCREEN_MAP.md), [design tokens](design/stitch/DESIGN.md), and local exports. Kept the existing styles, interaction hierarchy and control patterns. This was a source comparison; native typography, spacing, clipping, touch targets and animation were not visually signed off.

## Test results

- **Backend:** Ruff lint passed. Full suite against real disposable PostgreSQL: **468 passed, 0 skipped**. The new PostgreSQL regression file passes formatter check; repository-wide formatter check failed (94 files would reformat in the full check).
- **Mobile:** TypeScript passed; **982 passed, 6 skipped**, using bounded Windows test concurrency. The existing skips are remote-only Guess variants (movie, dialogue, logo, brand) and Emoji Guess variants (celebrity, brand). The `lint` script only prints `expo lint skipped`.
- **Android:** `:app:bundleRelease` passed (113,260,565-byte AAB) and `jarsigner -verify` verified the local signature with standard certificate/timestamp warnings. The Hermes export passed; `size:check` failed the two limits above. No store upload or device install was performed.
- **CMS/admin:** typecheck, ESLint, and Next.js production build passed. Local API checks are not a browser-based review of every CMS screen.
- **Dependency audit:** the frozen workspace install passed. The registry scan went from 73 findings (4 critical, 30 high) to 60 (0 critical, 25 high, 27 moderate, 8 low). `pnpm audit --audit-level=high` still exits 1; the remaining advisories need triage before release.
- **Workflows:** both definitions parsed successfully. The [last historical CI run inspected](https://github.com/BlackPrince2607/Playbyte/actions/runs/48995913225) failed backend Ruff on that commit. No remote CI or refresh workflows were triggered for this audit.
- **Repository check:** `git diff --check` passed.

## Release checklist

1. Make the Android bundle-size check pass, triage remaining dependency advisories, and rerun CI from the release commit.
2. With the current API/CMS in an authorized environment, run one real scheduled generation batch. Trace a generation-run ID to valid published rows, verify counts/duplicates/media, fetch those exact IDs via authenticated EN and HI feeds, and confirm they render on device. Verify a failed run reports failure and keeps the previous feed usable.
3. Use an Android device to run the full journey: fresh install, launch, cache and refresh, correct/wrong submissions and replay, game results and navigation, background/reopen, network loss/recovery, missing images, trailer playback, sign-in/account switching, Daily and Battle, notifications, and the inline/Stitch checklist. Do not infer this pass from an AAB build.

## Post-audit blocker resolution

### 1. Android build size — unresolved

The Android export contains 58 assets:

- 12 font files, 2,679,856 bytes: Inter Regular, Medium and Bold; JetBrains Mono Medium; Noto Sans Devanagari Regular, Medium, SemiBold and Bold; Space Grotesk Medium, SemiBold and Bold; and Ionicons. All 11 text fonts are loaded in `apps/mobile/App.tsx`, and Ionicons is used by the UI.
- 35 images, 3,404,815 bytes: 32 spot-the-difference pair images bundled for offline play, plus the coin, wordmark and lost-streak flame.
- 11 audio files, 465,954 bytes: four music loops and seven sound effects.

`pnpm size:check` still fails: **assetBytes 6,550,625 > 6,291,456** and **fontCount 12 > 9**. The Hermes bundle is 8,803,100 bytes, within its 9,437,184-byte limit.

The font-count limit of 9 is described in `docs/game-sdk/size-baseline.md` as Inter ×3, Space Grotesk, JetBrains Mono, Noto Devanagari ×3 and Ionicons. The current app loads three Space Grotesk weights and four Noto Sans Devanagari weights. Meeting a count of 9 would require removing three loaded font files, which the task excludes. The budget was not changed.

Reducing bytes was checked without changing assets:

- Re-encoding the bundled JPEGs with Pillow and `quality="keep"` changed decoded pixels, so it was not lossless. Lossy JPEG recompression could alter the differences users must find in Spot the Difference.
- PNG optimization did not reduce `coin.png` or `maja-wordmark.png`.
- Subsetting text fonts to Latin and Devanagari would save space, but stored content includes Greek, Cyrillic, Arabic, Bengali, Chinese, Korean and emoji characters. Removing those glyphs could change how stored content renders.

No asset, font or budget was changed. Resolving the font-count failure requires a decision to change the existing limit to match the fonts the app uses, or to change the typography. Neither was authorized here.

### 2. Dependency security — 25 high findings reduced to 2

All 25 high-severity findings were in transitive dependencies. Compatible patches were applied through pnpm overrides in `package.json` and `pnpm-lock.yaml`:

| Dependency | Previous version | Patched version | Advisories |
|---|---|---|---|
| `@grpc/grpc-js` | 1.9.16 | 1.13.6 | GHSA-m9gg-hp2v-232j |
| `brace-expansion` | 1.1.18 | 1.1.20 | GHSA-6j4f-fj2g-mc7p, GHSA-qhr7-859c-m2p7 |
| `brace-expansion` | 5.0.9 | 5.0.11 | GHSA-6j4f-fj2g-mc7p, GHSA-qhr7-859c-m2p7 |
| `compression` | 1.8.1 | 1.8.2 | GHSA-vc2v-76pw-4v95 |
| `node-forge` | 1.4.0 | 1.4.1 | GHSA-2g46-22mc-6gwp, GHSA-5x38-2vff-x55p, GHSA-6qrw-m8cv-hcxf, GHSA-7wch-p9px-956x, GHSA-8hrf-8g6f-7xwp, GHSA-hqq3-7jhf-c5jx, GHSA-jc66-7q78-782g, GHSA-rhr8-3pm8-cq29 |
| `postcss` | 8.4.31 | 8.5.18 | GHSA-6g55-p6wh-862q, GHSA-r28c-9q8g-f849 |
| `source-map-js` | 1.2.1 | 1.2.2 | GHSA-68fv-2mgg-jv7q |
| `websocket-driver` | 0.8.2 | 0.8.3 | GHSA-mxfr-rg9v-vp3c, GHSA-pgmr-8h6h-x8vv |
| `ws` | 8.21.3 | 8.23.0 | GHSA-37g9-w4hg-h9qr |
| `ws` | 7.5.13 | 7.5.14 | GHSA-37g9-w4hg-h9qr |
| `image-size` | 1.2.1 | 2.0.3 | GHSA-5p2g-fcmc-qvqq, GHSA-w3rx-r6r6-pgpr |

`image-size` 2.0.3 is a major version, but Metro 0.87 calls its default export. Version 2.0.3 still exposes that callable default export and returned the same dimensions as 1.2.1 for the app's PNG and JPEG samples. The Android export and release bundle succeeded with it installed.

Two high-severity findings remain. Their fixes require incompatible major upgrades, so they were not forced:

| Dependency | Installed | Advisory | Patched version | Why it remains |
|---|---|---|---|---|
| `zod`, transitive through `@expo/cli` 57.0.29 | 3.25.76 | GHSA-mrhx-c7xc-m3w5 | >=4.6.6 | `@expo/cli` requires `zod` `^3.25.76`. No patched 3.x release exists; 3.25.76 is the latest 3.x version. |
| `decode-uri-component`, transitive through React Navigation → `query-string` 7.1.3 | 0.2.2 | GHSA-qr28-fpjm-wq7f | >=0.5.1 | `query-string` requires `^0.2.2` and loads it with `require()`. Version 0.5.1 is an ES module. |

Final `pnpm audit`: **26 findings: 0 critical, 2 high, 22 moderate, 2 low**. The command exits 1 at the high-severity threshold. These two findings are in build tooling and navigation query parsing. They still prevent a clean high-severity audit.

A later rerun at 15:16 local time confirmed the same result: 0 critical, 2 high, 22 moderate and 2 low. The two high findings are `zod` 3.25.76 (`GHSA-mrhx-c7xc-m3w5`) and `decode-uri-component` 0.2.2 (`GHSA-qr28-fpjm-wq7f`).

An earlier saved triage report, written at 14:57 local time, recorded 25 high findings. That file predates the lockfile update at 15:08 and does not describe the current lockfile.

`pnpm audit` evaluates the pnpm lockfile. The ignored directory `apps/mobile/node_modules` also contains an older npm installation, recorded in `apps/mobile/node_modules/.package-lock.json` and dated 28 October 2026. Node resolution from `apps/mobile` finds these copies:

| Package | Version resolved from `apps/mobile` | Advisory |
|---|---|---|
| `node-forge` | 1.4.0, used by `apps/mobile/node_modules/@expo/code-signing-certificates` | Eight high-severity `node-forge` advisories listed above |
| `ws` | 7.5.13 | GHSA-37g9-w4hg-h9qr |
| `ws`, nested under `apps/mobile/node_modules/expo` | 8.22.0 | GHSA-37g9-w4hg-h9qr |

These stale copies are outside the pnpm dependency graph and are absent from the audit counts. They were not removed. A clean install from `pnpm-lock.yaml` should be used for release builds, and resolution from `apps/mobile` should be checked afterward so these older copies cannot be loaded.

### 3. Hosted API and CMS mismatch — outdated deployment

Hosted checks on `https://majaa-production.up.railway.app`:

| Route | Hosted result |
|---|---|
| `/health`, `/ready` | 200; database up |
| `/v1/admin/cms/session` | 404 `{"detail":"Not Found"}` |
| `/v1/admin/cms/generation` | 404 |
| `/v1/admin/content/inventory` | 404 |
| `/v1/admin/content/generation-plan` | 404 |
| `/v1/feed?limit=5&lang=hi` without authentication | 401 |

The hosted OpenAPI document lists the older admin routes, including `/v1/admin/moments`, `/v1/admin/content/items` and `/v1/admin/media/upload`, and does not list the CMS or planning routes.

The local checkout defines `/v1/admin/cms/session` in `backend/app/api/v1/admin_cms.py`, with router prefix `/admin/cms`, and includes that router in `backend/app/api/v1/__init__.py`. It defines `/v1/admin/content/inventory` and `/v1/admin/content/generation-plan` in `backend/app/api/v1/admin.py`.

`backend/app/api/v1/admin_cms.py` is untracked. The committed `backend/app/api/v1/__init__.py` on `origin/main` does not include `admin_cms`, and the committed admin routes do not include inventory or generation-plan. The latest scheduled refresh ran commit `d80245c`. This is an outdated deployment of committed code that predates the current CMS routes, rather than a path mismatch in the current implementation.

The current refresh script calls `/v1/admin/cms/generation/requests/claim` and `/v1/admin/content/generation-plan`. Those calls cannot succeed against the hosted API.

Required changes, pending authorization:

1. Review and commit the current backend CMS, content, feed and workflow changes together with their migrations `supabase/migrations/0018_feed_views_video.sql` through `0023_streak_repair.sql`.
2. Confirm which migrations are already present in production. A read-only check found the editorial tables, including `generation_runs`, `generation_requests`, `generation_rejections` and `editorial_audit_log`. Do not reapply migrations blindly.
3. Deploy the backend from that release commit to Railway, and deploy the admin application from the same commit.
4. Verify unauthenticated requests to `/v1/admin/cms/session`, `/v1/admin/content/inventory` and `/v1/admin/content/generation-plan` return 401 or 403 rather than 404. With an authorized admin credential, verify they return 200.
5. Check that the hosted OpenAPI document lists the CMS routes.
6. Run the scheduled refresh manually only with authorization, and confirm generation runs are recorded and partial failures fail the workflow.

Nothing was deployed.

### 4. Malformed production trivia

A read-only query found **42 live scored cards** with three options and one correct answer. They are 33 English and 9 Hindi cards, tagged `trivia` (32) or `quiz` (10), all of type `pulse`. They were created between 04:28 and 04:50 UTC on 21 December 2026, during the scheduled refresh that finished at 05:02 UTC. None has a generation batch ID. Sixteen of them have recorded responses, 17 responses in total.

Across all statuses, 2,547 scored records fail the rule: 42 live, 2 draft, 2 ready, 1 closed and 2,500 retired.

Why they were published: the committed `create_moment` in `backend/app/modules/cms/service.py`, which matches the deployed generation path, checked that a quiz had exactly one correct option but did not require four options. Pulse cards otherwise allow two to four options. The current checkout adds the four-option check to creation.

Current checkout protections:

- Creation rejects scored cards without four options and exactly one correct answer.
- CMS review approval publishes through the same creation endpoint, so approving a malformed candidate is rejected.
- CMS library edits reject scored content that does not have four options and one correct answer.
- Feed retrieval in `load_live_moments` excludes scored cards that fail that rule.
- **Gap found and fixed:** `transition_moment` allowed an existing draft or ready card to move to scheduled, ready or live without checking its option shape. Production has two malformed scored drafts and two malformed scored ready cards. `backend/app/modules/cms/service.py` now rejects those transitions for scored cards and cards tagged quiz or trivia. Closing and retiring invalid cards remain allowed. `backend/tests/test_scored_transition.py` covers this.

The hosted API runs the older code. Its committed feed service does not contain `_trivia_option_count_ok`, so exclusion of these cards by the hosted feed is not established.

Recommended correction, requiring authorization before any production change: after the current backend is deployed, quarantine the 42 live records through the existing lifecycle, `live → closed → retired`. This preserves the rows and their responses. Do not delete them, and do not add a fourth option to published cards that already have responses. Review the two malformed drafts and two malformed ready cards separately. The new transition check prevents them from advancing.

Full record details, including options, are in [malformed-live-trivia-2026-12-21.json](content/malformed-live-trivia-2026-12-21.json).

| ID | Language | Category | Options | Correct | Responses | Prompt |
|---|---|---|---:|---:|---:|---|
| `7e735b54-f421-456c-a1f5-e56b69e7bb7e` | en | maths | 3 | 1 | 1 | The next even number after 8 is… |
| `8868f7d7-e17f-4c7b-b774-af063de5351a` | en | maths | 3 | 1 | 0 | 12 + 8 − 5 equals… |
| `48008259-e68a-4782-bae4-2a25417c79c4` | en | maths | 3 | 1 | 0 | A 2:1 mix of water to milk. For 2 cups milk you need… |
| `79855388-40d7-4301-8a1e-a44926c9134d` | en | word-puzzles | 3 | 1 | 0 | I have keys but no locks, space but no room. What am I? |
| `13a40bea-f5a0-43ad-8355-37de0f9db277` | en | word-puzzles | 3 | 1 | 0 | Unscramble these letters to make a fruit: PLEAP |
| `37c749c3-8d25-4572-9d87-75d66875dc88` | en | word-puzzles | 3 | 1 | 0 | Complete the word: T_G_R |
| `1e7d3346-79a3-46b6-853b-e5ad96671d95` | en | word-puzzles | 3 | 1 | 1 | What has cities but no houses, and roads but no cars? |
| `b0f5ca8e-1d00-4a83-91a4-0884428eae3c` | en | math-puzzles | 3 | 1 | 0 | Which number does not belong: 3, 5, 7, 9, 11? |
| `faa30b76-187c-45ac-952e-b8a76803b701` | en | math-puzzles | 3 | 1 | 0 | A shirt costs ₹800. 25% off is… |
| `d4632b51-0885-4dd7-aeb4-e73a6dfbf98a` | en | math-puzzles | 3 | 1 | 0 | If all A are B, and this is A, then it is… |
| `17fda3d1-d04e-4d6c-ad94-c5df880fd9cc` | en | kpop | 3 | 1 | 0 | Translated lines on screen while you hear the original actors are… |
| `ed53f25d-d6dd-428d-a685-f70fd9795dfe` | en | kpop | 3 | 1 | 0 | You know every fan chant and the colour of the official light. Which concert habit is that? |
| `35cc154c-3ef3-45a5-9f95-7d43bad52b23` | en | kpop | 3 | 1 | 0 | Which group released the hit song 'Cheer Up'? |
| `b9697986-c954-4e18-8d24-d8001fc29846` | en | kpop | 3 | 1 | 0 | What was the title of EXO's debut album? |
| `44a535ad-507c-47f7-851d-eb0bc47d1d5e` | en | kpop | 3 | 1 | 0 | Which group is known for the song 'Love Scenario'? |
| `24bc01e4-0d6c-4f23-b515-73e35adfabb1` | en | kpop | 3 | 1 | 0 | Who is the main vocalist of TWICE? |
| `2ef92277-880d-4957-aa85-7a2cbbac44c7` | en | kpop | 3 | 1 | 0 | Which song did BTS win their first Grammy nomination for? |
| `a94d6385-8862-4962-8fc0-c5c18666b261` | hi | football | 3 | 1 | 0 | किस क्लब ने UEFA चैम्पियंस लीग में सबसे ज्यादा खिताब जीते हैं? |
| `571d3c86-ed7f-4c0c-bf2a-f793d6e6198f` | en | football | 3 | 1 | 0 | Two local clubs play each other and the city splits. What is that match called? |
| `8a73e64e-7a8b-4c2d-9229-f281bb5fd587` | en | football | 3 | 1 | 0 | A sport uses a round ball and a goal, and outfield players may not handle the ball. Which sport is it? |
| `ccd3ac81-0613-4d43-b6a2-3a228a749c13` | en | cricket | 3 | 1 | 0 | A batter scores a hundred runs in one innings. What is that score called? |
| `5929e043-e4ea-4d70-a2ec-5849e5282523` | en | cricket | 3 | 1 | 1 | The fielding side is limited in how many fielders can be outside the circle at the start of a T20. What is that phase called? |
| `330152ac-0489-4c36-9b32-c1acc822caad` | en | cricket | 3 | 1 | 0 | Who was the captain of India during the 2011 World Cup? |
| `fe3d9609-0d6b-4165-a9e8-044a80fd2f95` | en | cricket | 3 | 1 | 0 | Who is known as the 'Master Blaster'? |
| `b9334195-068d-4f13-8c69-731e9378d172` | en | cricket | 3 | 1 | 0 | Which player has the record for fastest ODI century? |
| `0733c674-ea65-44c0-a64e-afe6b75b4776` | en | cricket | 3 | 1 | 1 | Who has the most runs in T20 internationals as of 2026? |
| `1b21a46b-d808-4b53-a581-3d086675211b` | en | tv-serials | 3 | 1 | 1 | The main romantic pair of a serial are usually called the… |
| `46d63653-060a-4376-a31c-af754300df54` | en | tv-serials | 3 | 1 | 0 | An episode that reveals a major secret is often called a… |
| `53d85141-6749-4ef2-b778-c9f11c3b4ccc` | en | tv-serials | 3 | 1 | 1 | A long-running daily Indian family drama is often called a… |
| `b1020a30-6df4-4a99-81f5-05026a62e7b9` | en | mythology | 3 | 1 | 0 | Who was known as the 'trickster god' in Indian mythology? |
| `87bec281-a5d2-43f2-a33f-0ece269a324a` | en | mythology | 3 | 1 | 0 | In the Ramayana, who helped Rama to rescue Sita from Ravana? |
| `d8fbc7c5-4ecb-4c06-bf4f-0564e0f5ebd0` | en | mythology | 3 | 1 | 0 | Who is known for his unwavering commitment to truth in the Mahabharata? |
| `69d377f3-11c1-4280-b839-9308cc78bf87` | hi | bollywood | 3 | 1 | 1 | किस अभिनेता ने 'कबीर सिंह' में मुख्य भूमिका निभाई? |
| `f87fc2e1-39e1-4763-86c7-1dce92c7dbf7` | hi | bollywood | 3 | 1 | 1 | किस फ़िल्म ने ओपनिंग डे पर सबसे ज्यादा कमाई की थी? |
| `f4ca28da-3750-4675-9594-4cc3055433fc` | hi | bollywood | 3 | 1 | 1 | 'तुमhare साइड में मैं हूं, तुम्हारी नही हो सकती' किस फिल्म का डायलॉग है? |
| `669496fa-955f-461d-aca0-c936cc9faf4f` | hi | bollywood | 3 | 1 | 1 | किस फ़िल्म में यह डायलॉग है: 'बड़े बड़े देशों में ऐसी छोटी छोटी बातें होती रहती हैं'? |
| `86a43bb6-0815-4984-b50c-9fb19f258ce6` | hi | bollywood | 3 | 1 | 1 | किस फ़िल्म ने 2020 में सर्वश्रेष्ठ फ़िल्म का राष्ट्रीय पुरस्कार जीता? |
| `9e4f73db-e4e4-4b76-afde-e50902c0ed3b` | hi | bollywood | 3 | 1 | 2 | यह फ़िल्म किसकी है: 'कहानी में जबरदस्त मोड़'? |
| `5a6ad77a-8f1e-4683-a9d2-e1e1aa3a1454` | hi | bollywood | 3 | 1 | 1 | किस फ़िल्म में यह डायलॉग है: 'All is well'? |
| `f929438a-3a6b-4b27-b290-fc3cd1233f9c` | hi | bollywood | 3 | 1 | 1 | '3 इडियट्स' में रघु की भूमिका किसने निभाई? |
| `ba6315c8-270e-4ed8-86e4-a362a597ba28` | en | bollywood | 3 | 1 | 1 | A film you leave the house to see on a large shared screen is a… |
| `18a9aa7b-c7c5-4e07-81e0-6e0337c7cf5d` | en | bollywood | 3 | 1 | 1 | Playing a film you have already finished is a… |

### 5. Production content delivery — not verified on the hosted API or app

Production still has 359 cards with status `live`: 209 English and 150 Hindi. At 09:38 UTC, **310 of those live cards had passed their `ends_at` time**: 162 English and 148 Hindi. All 29 live Hindi scored cards had expired. The latest scheduled refresh listed by GitHub is [run 50726201445](https://github.com/BlackPrince2607/Playbyte/actions/runs/50726201445), started at 04:10 UTC. No later run was listed, although the workflow is scheduled every four hours.

The current checkout's feed selection was run against the production database inside a read-only transaction. This is not a hosted API response:

- English: 26 live moments passed the eligibility filters. The generated feed returned 10 moments, 8 of which referenced images. None of the 42 malformed cards was included.
- Hindi: 2 live moments passed the eligibility filters, and the generated feed returned those 2. Neither referenced an image. None of the malformed cards was included.

No authenticated production session was available. Creating a guest session would write to the production `guest_sessions` table, and the hosted feed endpoint records moment views, so neither was called. Delivery through the hosted authenticated feed and display in the mobile app remain unverified for English and Hindi. Refresh-failure behavior is covered by mobile tests, not by a device.

### 6. Android release verification

`:app:bundleRelease` succeeded with the existing release configuration. The output `apps/mobile/android/app/build/outputs/bundle/release/app-release.aab` is 113,260,757 bytes, and `jarsigner -verify` reported `jar verified`. It was not uploaded.

`adb devices` listed no device, and no Android emulator image is installed. Launch, login, Google sign-in, feed behavior, refresh indicator, polls, trivia, games, Daily Arena, Battle, images, trailers, navigation, gestures, reopening and network failures were **not verified on a device or emulator**.

### Follow-up test results

- Backend: **492 passed, 0 skipped** against disposable PostgreSQL. Ruff lint passed. The new transition test is formatted. The CMS service file still has pre-existing formatting differences.
- Mobile: TypeScript passed; **983 passed, 6 skipped, 0 failed**.
- Admin: ESLint, TypeScript and the Next.js 15.5.28 production build passed.
- Frozen dependency installation passed.
- Android release bundle built and its signature verified.
- Android size check failed on asset bytes and font count.
- Dependency audit failed with 2 high-severity findings.
- `git diff --check` passed.

### Files changed in this follow-up

- `package.json` and `pnpm-lock.yaml`: compatible dependency security overrides.
- `backend/app/modules/cms/service.py`: block malformed scored cards from moving toward publication.
- `backend/tests/test_scored_transition.py`: regression tests for that transition check.
- `docs/content/malformed-live-trivia-2026-12-21.json`: read-only snapshot of the 42 affected live records.
- `docs/pre-release-audit-2026-12-21.md`: this follow-up.

### Remaining blockers

1. Android size check fails: 6,550,625 asset bytes and 12 fonts.
2. Two high-severity dependency advisories remain in the pnpm audit: `zod` and `decode-uri-component`. Older vulnerable copies of `node-forge` and `ws` also remain in the ignored `apps/mobile/node_modules` directory and can be resolved from the mobile app.
3. Hosted API does not serve the current CMS and generation routes.
4. 42 malformed live scored cards remain in production pending an authorized quarantine. Hosted feed exclusion is unverified.
5. Most live production content has expired, and no refresh run after 04:10 UTC was listed.
6. Authenticated production feed delivery and Android device behavior are unverified.

### Recheck at 15:30 local time

The outstanding blockers were checked again without deploying, publishing an APK, or changing production records.

- **Android size:** `pnpm --dir apps/mobile size:check` exported the Android bundle and failed again with **assetBytes 6,550,625 > 6,291,456** and **fontCount 12 > 9**. The Hermes bundle was 8,596.8 KB. The export still contains 58 assets: 12 fonts, 35 images and 11 audio files. No exported assets are byte-for-byte duplicates. Rewriting the font files with fontTools left the text fonts unchanged and reduced Ionicons by 68 bytes. The 11 audio files are already mono AAC at about 40–72 kb/s. Converting the bundled images to lossless WebP preserved decoded pixels for 34 of 35 images, but the JPEG files became much larger as lossless WebP. Using lossless WebP only where it was smaller and pixel-identical would save **9,547 bytes**, from `maja-wordmark.png`. That leaves the asset total far above the limit. Pillow's JPEG re-save with `quality="keep"` changed decoded pixels in all 33 exported JPEGs. The assets and budget remain unchanged.
- **Dependencies:** `pnpm audit --audit-level high` exited 1. The result is **26 findings: 0 critical, 2 high, 22 moderate, 2 low**. The high findings are `decode-uri-component` 0.2.2 (`GHSA-qr28-fpjm-wq7f`, patched in >=0.5.1) and `zod` 3.25.76 (`GHSA-mrhx-c7xc-m3w5`, patched in >=4.6.6). Both are transitive. The latest published Zod 3 release is still 3.25.76, and `@expo/cli` 57.0.29 requires `^3.25.76`. `decode-uri-component` 0.5.1 is an ES module, and `query-string` 7.1.3 loads it with `require()`. `pnpm-lock.yaml` still records the compatible security overrides. The ignored `apps/mobile/node_modules` directory still contains `node-forge` 1.4.0, `ws` 7.5.13 and nested `ws` 8.22.0. Resolution from `apps/mobile/src` still selects `node-forge` 1.4.0 and `ws` 7.5.13. The root installation contains `node-forge` 1.4.1 and `ws` 7.5.14.
- **Hosted API:** `/health` and `/openapi.json` returned 200. `/v1/admin/cms/session` and `/v1/admin/content/inventory` still returned 404. The hosted OpenAPI document contains 83 paths and lists no CMS, inventory or generation-plan route. `backend/app/api/v1/admin_cms.py` is still untracked and defines prefix `/admin/cms`. The mismatch remains an outdated deployment.
- **Production content:** a read-only transaction at 09:56:44 UTC found the same 42 live malformed scored cards, 33 English and 9 Hindi. Other malformed scored records were 2 English drafts, 2 English ready cards, 1 English closed card, and 2,500 retired cards. Live cards remained 209 English, of which 162 had expired, and 150 Hindi, of which 148 had expired. `generation_runs` still contained 0 rows. The latest listed refresh run is still [50726201445](https://github.com/BlackPrince2607/Playbyte/actions/runs/50726201445), started at 04:10 UTC. CMS review approval still publishes through `_publish_candidate` and `post_moment`, which uses creation validation. `backend/tests/test_scored_transition.py`: **21 passed**.
- **Delivery and devices:** authenticated hosted feed delivery and rendering in the mobile app remain unverified. `adb devices` listed no device. The local release bundle remains 113,260,757 bytes, last written at 15:13. It was not uploaded or installed.

**The release decision remains NOT READY.**

### Blocker review at 15:40 local time

#### Android assets and fonts — open

The Android export contains 58 assets, totaling 6,550,625 bytes:

| Group | Files | Bytes | Usage |
|---|---:|---:|---|
| Fonts | 12 | 2,679,856 | Ionicons 389,724; Inter Regular, Medium, Bold 342,408 / 342,892 / 344,072; Noto Sans Devanagari Regular, Medium, SemiBold, Bold 221,084 / 221,652 / 221,752 / 221,652; JetBrains Mono Medium 114,920; Space Grotesk Medium, SemiBold, Bold 86,612 / 86,572 / 86,516 |
| Spot-the-difference images | 32 | 3,311,678 | Left and right images for 16 pairs, referenced by `spotAssets.ts` and bundled for offline play |
| Other images | 3 | 93,137 | `coin.png` 49,530; `streak-lost-flame.jpg` 23,118; `maja-wordmark.png` 20,489 |
| Audio | 11 | 465,954 | Music: calm 137,232, home 119,120, think 94,561, arcade 72,590. Effects: complete 13,682, level-up 8,217, time-up 6,586, correct 5,874, wrong 3,596, tick-urgent 2,477, tick 2,019 |

`apps/mobile/App.tsx` loads all 11 text-font weights through per-weight imports. `apps/mobile/src/theme/typography.ts` uses all three Space Grotesk weights, all three Inter weights and JetBrains Mono. `LanguageContext.tsx` uses the four Noto Sans Devanagari weights. Ionicons is imported across the UI. Every exported asset matched a referenced source file.

The asset total exceeds 6,291,456 by **259,169 bytes**. The font `post` tables store glyph names and total 219,558 bytes. Converting those tables to a format without glyph names would keep the glyph outlines, but that saving alone is smaller than the overage. Removing glyph names was not applied. The previous lossless image and font checks found no combination that closes the gap while preserving pixels and glyphs.

The font count is 12 against a limit of 9. The limit in `docs/game-sdk/size-baseline.md` lists one Space Grotesk file and three Noto Sans Devanagari files. The current typography loads three Space Grotesk weights and four Noto Sans Devanagari weights. Reducing the count to 9 would remove loaded weights.

`pnpm --dir apps/mobile size:check` failed again:

- `assetBytes: 6550625 > 6291456`
- `fontCount: 12 > 9`
- Hermes bundle: 8,803,100 bytes, within 9,437,184

No asset, font or budget was changed.

#### Dependency vulnerabilities — open

`pnpm audit --audit-level high` exited 1: **26 findings: 0 critical, 2 high, 22 moderate, 2 low**.

| Advisory | Package | Version | Dependency path | Fixed version | Compatibility |
|---|---|---|---|---|---|
| GHSA-mrhx-c7xc-m3w5 | `zod` | 3.25.76 | `apps/mobile > expo > @expo/cli > zod` | >=4.6.6 | Transitive. `@expo/cli` requires `^3.25.76`. The latest Zod 3 release is 3.25.76. |
| GHSA-qr28-fpjm-wq7f | `decode-uri-component` | 0.2.2 | `apps/mobile > @react-navigation/bottom-tabs > @react-navigation/native > @react-navigation/core@7.21.13 > query-string@7.1.3 > decode-uri-component` | >=0.5.1 | Transitive. Version 0.5.1 is an ES module. `query-string` 7.1.3 uses `require('decode-uri-component')`. `query-string` 10.0.1 no longer depends on it, but that is a major upgrade of a navigation dependency. |

Neither major upgrade was applied.

Older copies remain in the ignored directory `apps/mobile/node_modules`, whose `.package-lock.json` is dated 28 October 2026:

| Copy | Version | Resolved by |
|---|---|---|
| `apps/mobile/node_modules/node-forge` | 1.4.0 | Node resolution from `apps/mobile/src` and from `apps/mobile/node_modules/@expo/code-signing-certificates` |
| `apps/mobile/node_modules/ws` | 7.5.13 | Node resolution from `apps/mobile/src` |
| `apps/mobile/node_modules/expo/node_modules/ws` | 8.22.0 | Nested under the older local Expo copy |

The root installation resolves `node-forge` 1.4.1, `ws` 7.5.14 and `ws` 8.23.0 for `@expo/cli`.

The release source map `apps/mobile/android/app/build/intermediates/sourcemaps/react/release/index.android.bundle.packager.map` contains 2,301 sources. It contains no source from `node-forge`, the `ws` package, `decode-uri-component`, `query-string`, `zod` or `@expo/code-signing-certificates`. It does include modules from `apps/mobile/node_modules`, including React Navigation core. These vulnerable packages were not found in the JavaScript bundle shipped by the release build. They remain installed for local tooling. The old local copies were not deleted.

`pnpm install --frozen-lockfile --lockfile-only` reported that the lockfile was up to date. pnpm prints a warning that overrides in the `package.json` `pnpm` field are ignored, while `pnpm-lock.yaml` still records those overrides and the audit reflects the patched versions.

#### Hosted backend and CMS — open, deployment not authorized

Hosted `/v1/admin/cms/session` and `/v1/admin/content/inventory` returned 404 again. The latest commit, `f20d29e`, does not contain `backend/app/api/v1/admin_cms.py`, migrations 0018–0023, the inventory and generation-plan routes, or the four-option creation check. The current checkout registers `admin_cms` in `backend/app/api/v1/__init__.py`.

Railway builds the API from `backend/Dockerfile`, with root directory `backend`, as configured in `backend/railway.toml`.

Files required in the release commit:

- API routing: `backend/app/api/v1/__init__.py`, `backend/app/api/v1/admin_cms.py`, `backend/app/api/v1/admin.py`, `backend/app/api/v1/content.py`, `backend/app/api/v1/feed.py`, `backend/app/api/v1/me.py`, `backend/app/api/v1/economy.py`.
- Access and models: `backend/app/common/admin.py`, `backend/app/infrastructure/postgres/models.py`.
- CMS: `backend/app/modules/cms/service.py`, `backend/app/modules/cms/editorial.py`, `backend/app/modules/cms/analytics.py`.
- Content: `backend/app/modules/content/service.py`, `demand.py`, `duplicates.py`, `freshness.py`, `inventory.py`, `lifecycle.py`, `publication.py`, `quality.py`, `quality_monitoring.py`, `topics.py`.
- Feed: `backend/app/modules/feed/service.py`, `ranking.py`, `stock.py`, `insights.py`, `exposure.py`, `game_interests.py`.
- Related backend behavior: `backend/app/modules/responses/service.py`, `backend/app/modules/sharing/service.py`, `backend/app/modules/leaderboard/daily.py`, `backend/app/modules/economy/rules.py`, `backend/app/modules/economy/service.py`.
- Generation: `backend/scripts/content_gen/`, `scripts/refresh_feed_content.py`, `scripts/seed_question_pack_db.py`, `.github/workflows/refresh-feed-content.yml`.
- CMS application: `apps/admin/package.json`, `apps/admin/src/app/layout.tsx`, `apps/admin/src/app/page.tsx`, `apps/admin/src/lib/api.ts`, `apps/admin/src/lib/supabase.ts`, `apps/admin/src/lib/cms.ts`, and the new pages under `apps/admin/src/app/{audits,editorial,generation,insights,library,quality,review}/` and `apps/admin/src/components/cms/`.
- Migrations: `supabase/migrations/0018_feed_views_video.sql`, `0019_content_intelligence.sql`, `0020_demand_inventory.sql`, `0021_content_quality.sql`, `0022_editorial_cms.sql`, `0023_streak_repair.sql`.
- Dependency files: `package.json`, `pnpm-lock.yaml`, and the backend tests covering these changes.

The shared checkout also contains changes from other lanes. Review the release commit so it includes the files above and excludes unrelated work only after checking dependencies between them. No commit was created.

Deployment checklist, pending authorization:

1. Create the reviewed release commit and push it to the branch Railway deploys.
2. Compare production tables and columns with migrations 0018–0023. Production already has `generation_runs`, `generation_requests` and `generation_rejections`. Apply only missing migrations.
3. Deploy the backend from that commit with the existing Railway Dockerfile configuration.
4. Deploy the admin application from the same commit.
5. Confirm `/health` and `/ready` return 200.
6. Confirm unauthenticated requests to `/v1/admin/cms/session`, `/v1/admin/content/inventory`, `/v1/admin/content/generation-plan` and `/v1/admin/cms/generation/requests/claim` return 401 or 403 instead of 404.
7. With an authorized admin credential, confirm those routes return successful responses and that `/openapi.json` lists them.
8. Confirm the CMS signs in and loads inventory, review and generation pages.
9. Run the refresh workflow only with authorization. Confirm generation runs are recorded and incomplete publication fails the workflow.

#### Malformed production trivia — open, correction requires approval

A read-only transaction at 10:06:37 UTC found all **42** IDs from `docs/content/malformed-live-trivia-2026-12-21.json`. All 42 still have status `live`, 3 options and 1 correct answer. They are 33 English and 9 Hindi records. Sixteen have responses, totaling 17 responses. Twenty-one of the 42 have passed `ends_at`.

The current checkout rejects malformed scored cards during creation and during transitions to `scheduled`, `ready` and `live`. CMS review approval calls `_publish_candidate`, which calls `post_moment` and creation validation. The current feed query excludes scored cards without four options and one correct answer. The committed backend at `f20d29e` does not contain the four-option creation check or `_trivia_option_count_ok`.

`responses.moment_id` references `moments.id` with `ON DELETE CASCADE`. Deleting a moment would delete its responses. Status transitions update the moment row and leave response rows in place.

Correction plan for approval:

1. Export the 42 moment rows, their options and their responses before changing anything. The existing snapshot lists the records and options.
2. Deploy the current backend so feed retrieval excludes malformed scored cards and transitions cannot publish malformed drafts or ready cards.
3. After approval, move each of the 42 records from `live` to `closed` through `POST /v1/admin/moments/{id}/transition`. Closing removes the record from the live feed and preserves its options and responses.
4. Keep the records at `closed` if reversal through the lifecycle may be needed later. `closed` can move only to `retired`, and `retired` has no outgoing transition. Moving to `retired` cannot be reversed through the lifecycle API.
5. If retirement is approved, move the closed records to `retired`. Restoring either status afterward would require a separately approved database update from the saved snapshot.
6. Verify the 42 records are absent from authenticated English and Hindi feeds, and verify that their response counts remain 17.
7. Review the 2 malformed drafts and 2 malformed ready cards before any transition.

No production record was changed.

#### Production content lifecycle — open

At 10:06 UTC, production had 209 live English cards and 150 live Hindi cards. All were created between 04:27 and 04:51 UTC. Of these, 162 English and 148 Hindi cards had passed `ends_at`. English cards without an end time numbered 47. Hindi cards without an end time numbered 0. English end times ranged from 08:11 to 08:26 UTC. Hindi end times ranged from 08:12 to 12:16 UTC.

The latest scheduled refresh is [run 50726201445](https://github.com/BlackPrince2607/Playbyte/actions/runs/50726201445), on commit `d80245c`, from 04:10 to 05:02 UTC. Its log ends with `Refresh done: retired=328 created=359 failed=1`. The workflow remains active and is scheduled every four hours. No run after 04:10 UTC is listed. The available run history does not show why later scheduled runs did not occur.

The committed refresh script publishes a batch and then retires the previous live feed. It assigns a publication window from `--window-hours 4`. Cards whose window has ended keep status `live` until a later refresh retires them. Feed retrieval excludes cards whose `ends_at` has passed, in both the committed and current feed services. Expired rows therefore remain stored as `live` while being excluded from feed results.

`generation_runs` and `generation_requests` each contain 0 rows. The committed refresh script does not call the generation-run or CMS request endpoints. The current refresh script calls `/v1/admin/cms/generation/requests/claim`, `/v1/admin/content/generation-plan` and `/v1/admin/content/generation-runs/{runId}/finish`. Those routes are absent from the hosted API, and the current script is not in the commit used by the scheduled workflow. Generation bookkeeping is empty because the deployed refresh path does not write those records.

Fresh content cannot yet be confirmed in the mobile application because:

- The hosted API runs the older backend.
- Most live cards have expired.
- No refresh has run since the 04:10 UTC batch.
- No authenticated production feed request was made, because guest-session creation and feed view recording write production data.
- No Android device or emulator was available to observe the application.

#### Verification

- Backend: **467 passed, 25 skipped**. The skipped tests require `TEST_DATABASE_URL`, including the PostgreSQL concurrent-vote test. The earlier run against disposable PostgreSQL passed 492 tests with no skips. Ruff lint passed.
- Mobile: TypeScript passed. **983 passed, 6 skipped, 0 failed** out of 989 tests.
- CMS: ESLint, TypeScript and the Next.js production build passed.
- Android size check: failed with 6,550,625 asset bytes and 12 fonts.
- Dependency audit: exited 1 with 2 high-severity findings.
- Frozen lockfile check: up to date.
- `git diff --check`: passed.
- Previous feed refresh handling remains in `FeedScreen.tsx`, and concurrent vote locking remains in `backend/app/modules/responses/service.py`.
- `adb devices` listed no device.

#### Files changed in this review

- `docs/pre-release-audit-2026-12-21.md`: this review, deployment checklist and production correction plan.

**The final release decision remains NOT READY.**

### Release preparation at 15:55 local time

#### Android asset optimization — open

The 32 Spot-the-Difference images are 800×500 baseline JPEGs with 4:2:0 chroma sampling, totaling 3,311,678 bytes. `docs/content/spot-pairs/bake_bundled_pairs.py` saves them at JPEG quality 92.

Re-encoding the 32 pair images and `streak-lost-flame.jpg` as progressive JPEGs with Pillow `quality="keep"` reduced those files from 3,334,796 to 3,085,477 bytes, a saving of 249,319 bytes. That is 9,850 bytes short of the 259,169-byte overage. The re-encoding changed decoded pixels in every file. The worst PSNR was 51.4 dB, and individual channel values changed by up to 11. Comparing each left and right image, 2,480 pixels changed whether they belonged to the set of pixels that differ between the pair by more than 12 levels. Those changes can affect the differences players look for, so the images were not replaced.

Lossless WebP previously made the JPEG images larger. No lossless JPEG optimizer was installed. The font files remain the 12 loaded fonts listed above. The size limits were not changed.

`pnpm --dir apps/mobile size:check` failed with **assetBytes 6,550,625 > 6,291,456** and **fontCount 12 > 9**.

#### Dependency vulnerabilities — open

`pnpm audit --audit-level high` exited 1 with **26 findings: 0 critical, 2 high, 22 moderate, 2 low**.

| Package | Advisory | Where it is used | Release JavaScript bundle |
|---|---|---|---|
| `zod` 3.25.76 | GHSA-mrhx-c7xc-m3w5, memory exhaustion while validating oversized arrays; fixed in 4.6.6 | Transitive dependency of `@expo/cli`, which is build tooling | Not present in the release source map |
| `decode-uri-component` 0.2.2 | GHSA-qr28-fpjm-wq7f, quadratic processing of malformed percent-encoded input; fixed in 0.5.1 | Transitive dependency of React Navigation through `query-string` 7.1.3 | Not present in the release source map |
| `node-forge` 1.4.0 in `apps/mobile/node_modules` | Older vulnerable copy | Resolved by Node from `apps/mobile/src` and by the older local `@expo/code-signing-certificates` | Not present in the release source map |
| `ws` 7.5.13 and nested `ws` 8.22.0 in `apps/mobile/node_modules` | Older vulnerable copies | Resolved by Node from `apps/mobile/src` | Not present in the release source map |

The release source map contains 2,301 sources and no source from these packages. They are installed for development and build tooling. The audit still reports the two high-severity findings, and the stale copies remain on disk. No dependency version was changed.

#### Hosted backend and CMS — implemented locally, deployment pending

The local backend application registers 125 routes. In-process requests without credentials returned:

| Route | Local response |
|---|---:|
| `GET /v1/admin/cms/session` | 403 |
| `GET /v1/admin/content/inventory` | 403 |
| `GET /v1/admin/cms/generation` | 403 |
| `POST /v1/admin/content/generation-plan` | 403 |
| `POST /v1/admin/cms/generation/requests/claim` | 403 |

The same hosted routes `/v1/admin/cms/session`, `/v1/admin/content/inventory` and `/v1/admin/content/generation-plan` returned 404.

The CMS calls `/v1/admin/cms/session`, `/v1/admin/cms/overview`, `/v1/admin/cms/quality`, `/v1/admin/cms/review`, `/v1/admin/cms/library`, `/v1/admin/cms/generation`, `/v1/admin/cms/generation/requests`, `/v1/admin/cms/audits` and `/v1/admin/cms/lifecycle/repeated-concepts`. The local backend defines these routes under the `/admin/cms` prefix. The CMS production build includes `/`, `/audits`, `/editorial`, `/generation`, `/insights`, `/library`, `/library/[kind]/[id]`, `/quality` and `/review`.

The release file list and deployment checklist are in the previous section. No release commit was created. The shared working tree contains changes from several lanes, including mobile UI, economy and streak work, and creating a commit would require selecting files from that shared tree. Deployment was not authorized.

#### Content-generation lifecycle

The scheduled run at 04:10 UTC used commit `d80245c`, which was the latest commit on `main` at that time. Commit `f20d29e` was added to `main` at 15:24 local time and changes public account-deletion and privacy pages. The current refresh script, workflow changes and CMS generation routes remain uncommitted, so scheduled runs use the committed refresh implementation.

The committed script returns success when `failed == 0 or created > 0`. The 04:10 UTC run published 359 cards and reported `failed=1`, from an image that failed hydration, and the workflow concluded successfully. The current script returns failure when publication is incomplete. Its tests cover shortfalls, partial transitions, planner failure and generation-run acknowledgement failure, and confirm that incomplete runs leave earlier content in place.

The current script records generation runs through `/v1/admin/content/generation-runs/{runId}/finish` and CMS requests through `/v1/admin/cms/generation/requests/{id}/finish`. Production `generation_runs` and `generation_requests` still contain 0 rows because that implementation is not deployed and the hosted API does not expose those routes.

Expired cards keep status `live`. Feed retrieval excludes cards after `ends_at`. A successful refresh in the current script retires expired earlier cards through `closed` and `retired`. No later refresh has run since 04:10 UTC.

The current script confirms that each publication transition reaches `live`. It does not request `/v1/feed` to confirm that published cards are returned by the feed API.

#### Production malformed trivia

At 10:20:25 UTC, all 42 snapshot IDs were still `live`, with 3 options and 1 correct answer. Sixteen records had responses, totaling 17 responses. The correction plan in the previous section preserves records and responses by closing the cards through the lifecycle endpoint. It has not been executed.

#### Production-to-app verification

The backend release has not been deployed. Production generation, CMS publication, authenticated feed delivery and mobile display were not verified for English or Hindi. No production generation was triggered, no guest session was created, and no production record was changed.

#### Verification results

- Backend: **467 passed, 25 skipped**. Ruff lint passed. Focused refresh, transition, editorial CMS, feed, freshness and lifecycle tests: **120 passed**.
- Mobile: TypeScript passed. **983 passed, 6 skipped, 0 failed** out of 989 tests. These tests include feed cache and refresh, local responses, game sessions, Daily Arena cache, matchmaking, and trailer URL parsing.
- CMS: ESLint and TypeScript passed. The first production build failed while resolving Google font modules. The retry compiled successfully and exited 0.
- Android size check: failed with 6,550,625 asset bytes and 12 fonts.
- Dependency audit: exited 1 with 2 high-severity findings.
- `git diff --check`: passed.
- Existing Android release bundle: 113,260,757 bytes, written at 15:13. It was not rebuilt or uploaded.
- `adb devices`: no device.

#### Status

| Area | Implemented and tested locally | Ready for deployment | Verified in production | Verified on Android device | Requires authorization or manual verification |
|---|---|---|---|---|---|
| Android size | No passing optimization found | No | Not applicable | No | Size and font-count limits remain unmet |
| Dependencies | Earlier compatible overrides remain | Audit still has 2 high findings | Not applicable | Not applicable | Two high findings remain |
| Backend and CMS | Routes and CMS pages present locally | Pending release commit and authorization | Hosted routes return 404 | Not applicable | Commit, migration review and deployment |
| Content generation | Current refresh bookkeeping and failure handling pass tests | Pending deployment of backend and workflow | Generation tables are empty | No | Deployment and authorized refresh |
| Malformed trivia | Validation and feed exclusion present locally | Correction plan prepared | 42 records remain live | No | Production correction |
| Production delivery | Not verified | Pending deployment | Not verified | Not verified | Authenticated production and device checks |

**The final release decision remains NOT READY.**
