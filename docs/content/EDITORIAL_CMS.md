# Editorial CMS and review platform

The internal CMS lives in the existing Next.js admin app at `apps/admin`. It uses the FastAPI backend under `/v1/admin/cms` and reuses the existing content generation, quality evaluation, publication validation, inventory, and topic lifecycle services.

## Screens

| Route | Purpose |
| --- | --- |
| `/` | Overview: published content, generated content, quality, approval and rejection rates, pending reviews, expiry, inventory by category and language, generation failures, recorded engagement and skip rates. Date, category and language filters. |
| `/review` | Human review queue with payload, quality dimensions, verification, sources, duplicate results, rejection reasons and improvements. Actions: approve, reject, edit and resubmit, request regeneration, flag for factual investigation. |
| `/library`, `/library/[kind]/[id]` | Published, expired, archived and invalidated feed cards and game items. Search and filters, detail view, edit, archive, invalidate, audit history, mobile card preview. |
| `/generation` | Generation runs, category-language combinations, trigger reasons, outcomes, model calls, cost, errors, inventory and demand. Manual generation plan and refresh requests. |
| `/quality` | Quality trends, five dimensions, English and Hindi comparison, category comparison, duplicate, factual, weak poll and invalid quiz rates, human review outcomes. |
| `/audits` | Daily, weekly and monthly audits with findings, metrics, examples, notes, action items, owner, status, completion time and comparison with the previous period. |
| `/editorial` | The earlier moments, seasonal windows and moderation console. |
| `/privacy`, `/data-deletion` | Public legal pages, unchanged and accessible without sign-in. |

## APIs

All routes require an admin identity through the existing `require_admin` check. The CMS sign-in form accepts the shared `ADMIN_API_KEY` and sends it as `X-Admin-Key`. A Supabase user listed in `admin_users` can still call the same routes.

| Method | Path |
| --- | --- |
| GET | `/v1/admin/cms/session` |
| GET | `/v1/admin/cms/overview` |
| GET | `/v1/admin/cms/quality` |
| GET | `/v1/admin/cms/review` |
| GET | `/v1/admin/cms/review/{rejection_id}` |
| POST | `/v1/admin/cms/review/{rejection_id}/actions` |
| GET | `/v1/admin/cms/library` |
| GET | `/v1/admin/cms/library/{kind}/{content_id}` |
| PATCH | `/v1/admin/cms/library/{kind}/{content_id}` |
| POST | `/v1/admin/cms/library/{kind}/{content_id}/archive` |
| POST | `/v1/admin/cms/library/{kind}/{content_id}/invalidate` |
| GET | `/v1/admin/cms/generation` |
| POST | `/v1/admin/cms/generation/requests` |
| POST | `/v1/admin/cms/generation/requests/{request_id}/cancel` |
| POST | `/v1/admin/cms/generation/requests/claim` |
| POST | `/v1/admin/cms/generation/requests/{request_id}/finish` |
| GET, POST | `/v1/admin/cms/audits` |
| GET, PATCH | `/v1/admin/cms/audits/{audit_id}` |
| GET | `/v1/admin/cms/audit-log` |

Review approval calls the existing `POST /v1/admin/moments` publication path with `qualityReviewApproved`. Mandatory quality, factual, topic and duplicate failures still reject the candidate.

## Roles

Roles come from `admin_users.role` and are enforced by the API.

- `viewer`: read only.
- `editor`: review decisions, content edits, archive, audit updates.
- `admin`, `owner`, `superadmin`: editor permissions plus manual generation requests and invalidation.
- Unknown role values are treated as read only.
- The automation key has admin permissions for scheduled jobs.

Existing `/v1/admin/*` endpoints keep their previous authorization behavior.

## Migration

`supabase/migrations/0022_editorial_cms.sql` adds:

- `editorial_audit_log`: admin identity, role, action, content identifier, previous and new values, reason, timestamp.
- `editorial_audits`: periodic audit history.
- `generation_requests`: manual generation and regeneration requests, with unique indexes that prevent duplicate active requests.

The tables have row level security enabled and no privileges for `anon` or `authenticated`. The existing `audit_logs` table is unchanged.

## Generation requests

Manual requests are queued. `scripts/refresh_feed_content.py` claims queued requests at the start of a refresh and marks them completed or failed at the end. Generation still follows the demand-aware plan.

If the backend has `GITHUB_DISPATCH_TOKEN` and `GITHUB_REPOSITORY`, a manual request also dispatches the `refresh-feed-content.yml` workflow. Optional variables: `GITHUB_REFRESH_WORKFLOW`, `GITHUB_REFRESH_REF`. Without them, the request waits for the next scheduled refresh.

## Deployment prerequisites

1. Apply `supabase/migrations/0022_editorial_cms.sql` after migrations 0019–0021.
2. Set `NEXT_PUBLIC_API_URL` and `NEXT_PUBLIC_APP_ENV` for the admin app. CMS sign-in uses the shared admin password; do not put `ADMIN_API_KEY` in the browser bundle.
3. Include the admin app origin in the backend `CORS_ORIGINS`.
4. Keep `ADMIN_API_KEY` as a strong secret of at least 32 characters on the API. Anyone who has that password can open the CMS.
5. Deploy the updated refresh script so queued generation requests are processed.

## Analytics sources

Engagement uses recorded `moment_views`, `responses`, `moment_likes` and `moment_shares`. Seeded counts displayed by the mobile action rail are not used. Retention uses distinct users and guest sessions with recorded responses, views or game plays.
