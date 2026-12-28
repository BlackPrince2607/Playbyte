# Automated content pipeline operations

## Purpose

The Playbyte content refresh workflow evaluates feed inventory, plans only the category/language pools that need replenishment, generates English and Hindi candidates, validates them, stages and promotes complete pools, and replenishes mini-game inventory. The existing backend planner and publication lifecycle remain authoritative.

## Scheduled execution

GitHub Actions runs `refresh-feed-content.yml` every four hours and serializes runs with the workflow concurrency group. Scheduled invocations pass `--scheduled`; manual dispatches remain manual and do not bypass the runtime schedule gate.

A scheduled invocation is intentionally a no-op unless the deployed backend runtime configuration has:

- `generation.scheduleEnabled = true`
- `generation.scheduleCron` set to the approved five-field cron expression

The workflow cron is the GitHub trigger. The runtime cron is an operational guard/configuration record; it does not dynamically change GitHub's scheduler. Keep both aligned when changing cadence. Each refresh is limited to 12 model calls across candidate generation and factual verification, with at most 4 requested cards per category/language job. The planner rotates work across the 26 pools over successive refreshes.

**Activation gate:** this branch does not enable the production runtime flag, change production secrets, deploy the backend, run migrations, or publish production content. After the PR is validated and the matching backend code is deployed, an operator must explicitly enable the runtime flag to activate generation.

## Required GitHub Actions secrets

- `MAJA_API_URL`
- `MAJA_ADMIN_KEY`
- `OPENAI_API_KEY`

The workflow fails before generation if any required secret is absent.

## Safety properties

- Only inventory-planned pools are generated; there is no full-catalog fallback when planning fails.
- Scheduled runs are checked by both the script and backend planner.
- Concurrent refreshes are serialized by GitHub Actions and generation claims are protected by backend locking.
- Candidate-level quality rejections are recorded but do not fail a pool that still reaches its target.
- Category/language pools are independent: a generation or publication failure in one pool must not block another pool from publishing.
- Shared feed inventory policy is min/target/max 6/12/24 cards per category/language pool, with a four-hour cooldown.
- English and Hindi are independent pools. Hindi cards are authored natively in Devanagari; English cards are not machine-translated into Hindi.
- `word-puzzles`, `math-puzzles`, and `maths` are quiz-only categories. Other categories use their category profile and format mix; opinion polls must not displace knowledge/trivia where a profile calls for knowledge-first content.
- Only registered CMS tags (`game`, `poll`, `quiz`, `trivia`) are sent to the publication API. Generator-only puzzle/difficulty/theme metadata stays in content metadata, not CMS tags.
- A failed pool retains its existing live cards; successful pools may retire only their own expired or superseded cards.
- The overall workflow remains non-green when any pool fails, so failures remain visible to monitoring and operators.
- Retirement happens only for a pool whose requested target was fully published.
- Targeted manual pool runs do not replenish game inventory.

## Validation and rollout

1. Merge/deploy backend changes only after CI passes and the PR diff is reviewed.
2. Run a manual targeted refresh against staging, starting with one category/language pool.
3. Verify generation-run records, rejection records, CMS statuses, published feed cards, and inventory counts.
4. Exercise a deliberate candidate rejection and a deliberate publication failure; confirm the former is observable without blocking a complete pool and the latter preserves the old feed.
5. Run a full staging refresh and mini-game replenishment.
6. Confirm scheduled invocation returns a clean no-op while `scheduleEnabled=false`.
7. Enable the runtime flag only after the above checks and production API compatibility checks pass.

## Pool isolation and user feed continuity

Generation is shared inventory work, not a separate model call for every user. The backend uses user interest selections and per-category/language inventory and engagement signals to decide what shared content to replenish. Feed delivery then selects eligible content for each user according to their interests, language, exposure, and feed rules. Selected categories are a strict eligibility filter; aggregate demand signals prioritize shared inventory generation and do not broaden an individual's feed. Engagement signals may rank eligible cards but never override category selection.

If a specific category/language pool is failing:

1. Keep the pool's current live cards available; do not retire them because another pool failed.
2. Pause only the affected category/language pair with `generation.disabledPools`, for example `word-puzzles:hi`. Do not disable the entire category or language when only one pool is failing.
3. Keep healthy pools running and publishing independently.
4. Fix the failing adapter, prompt, taxonomy, verification, or API contract and test it on staging.
5. Remove the exact pair from `generation.disabledPools` and verify inventory recovery.

Do not lower quality or factual-verification gates just to make a pool green. If a pool has too little eligible content, report that gap and preserve its existing content rather than silently substituting unrelated content.

## Failure response

- **Missing secrets/authentication:** stop; repair GitHub secrets or admin-key configuration. Do not retry blindly.
- **Planner/API failure:** inspect backend deployment compatibility and generation-plan logs. Existing live cards remain untouched.
- **Low inventory after a successful run:** inspect per-pool generation, rejection, and publication records; fix the failing category/language rather than forcing the entire catalogue.
- **Partial publication:** inspect transition history and rollback state before retrying. The refresh is not green until the requested pool target is fully published.
- **Unexpected retirement:** disable the runtime schedule flag immediately and inspect the generation run and publication history before further refreshes.

## Operational metrics

Track per run and per category/language: requested count, generated count, candidate rejection count by reason, staged count, published count, inventory before/after, model calls/cost, duration, retry count, and final status. Alert on failed runs, pool shortfalls, stale inventory, and repeated unproductive runs.
