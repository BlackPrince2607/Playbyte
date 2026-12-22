# Content verification, category quality and feed scaling

Rule version: `maja-verification-2026-12-22`.

This document describes the local implementation. Production data was not changed, no migration was applied, and nothing was deployed.

## Verification statuses

| Status | Meaning | Can publish |
| --- | --- | --- |
| `verified` | Independent support exists: a deterministic calculation or puzzle check, a curated evidence record with a source, or a cited reliable page that was retrieved and contains the quoted excerpt and the answer. | Yes |
| `review_required` | Evidence is missing, insufficient, unreliable, fabricated, conflicting, or the wording is ambiguous. | No |
| `rejected` | A deterministic check or evidence shows the marked answer is wrong, or the structure is broken. | No |
| `pending_verification` | The cited source could not be retrieved. | No |
| `not_required` | Opinion polls and choice pairs have no factual answer. Known false claims inside poll options are still rejected. | Yes |

A model verdict, a brief ID, a source URL by itself, a caller-supplied `verificationStatus`, and a human review flag do not make content verified. `last_verified_at` is set only when the verification status is `verified`.

## Architecture

`backend/app/modules/content/verification.py` is the central, content-type-aware service.

- `verify_moment` handles trivia, quizzes, event and brief cards, evergreen cards, polls, and opinion cards.
- `verify_fact_statement` checks Fact-or-Fake truth labels. A statement that is intentionally false is verified when it is labelled false, and rejected when it is labelled true.
- `verify_game_item` handles Fact-or-Fake items, emoji-guess items and their accepted alternatives, identification games, word groups, memory games, and find-the-difference items.
- `check_submitted_evidence` retrieves each cited HTTPS page on an allowlisted reliable host, requires the excerpt to appear on that page, requires the answer to appear in the excerpt, and sends negated, conflicting, unavailable, or unrelated evidence to review or pending.
- Results are stored in `moments.quality_details.verification` and `content_items.source.verification`, with status, method, content type, reason, evidence, verification time, and rule version.

## Pathway matrix

| Pathway | Before | After |
| --- | --- | --- |
| English generation agent | Model fact check for selected question types. A model pass counted as verified. | Every knowledge card goes to the model screen, including brief-linked cards. A model pass only screens the card. `verify_moment` sets the status from evidence. |
| Hindi generation agent | Same as English. | Same central check, with Hindi prompts asking for original Hindi and evidence. |
| Brief-linked and trend content | Skipped the model check and was labelled `source-verified`. | Checked like other factual cards. Brief membership is not evidence. |
| Event cards | Appended after generation and published through the refresh API. | Published through the same publication and transition checks. The incorrect “Shreyas Iyer scored 102 off 43” claim in the India–New Zealand brief was corrected to 42, and opinion cards repeating the old claim are rejected. |
| Evergreen content | Evaluated as `source-verified`. | No automatic verification label. Evidence decides. |
| Question-pack import (`scripts/seed_question_pack_db.py`) | Wrote moments directly and could set them live. | Each moment is verified. A blocked moment requested for live publication is stored as a draft. |
| Game-pack imports (`import_content`, `localize_content_hi`, admin item API) | Structural validation only. | All writes pass through `upsert_items`, which verifies each item. New or changed unverified approved items are stored as drafts. Unchanged items that were already approved stay approved. |
| Fact-or-Fake | No truth-label verification. | Each statement is compared with curated evidence or submitted evidence. |
| Emoji-guess | No alias collision check. | Missing answers or clues are rejected. An accepted alternative shared with a different answer needs review. A distractor equal to an accepted answer is rejected. |
| CMS creation and direct backend publication API | Source reference or brief could count as verification. | `prepare_publication` runs `verify_moment`. Unverified content is recorded in `generation_rejections` for review and is not published. |
| CMS editing | Live content could be edited without a factual check. | Edits to live, scheduled, or ready moments and approved items must pass verification. Emoji edits check alias collisions against stored peers. |
| CMS approval and transitions | Four-option structure and deterministic checks. | Transitions to scheduled, ready, and live run `verify_moment`, including stored retrieved evidence. |
| Scheduled generation and publication | Refresh labelled brief cards `source-verified`. Evidence was not sent to the API. | Refresh sends card evidence to the publication API, which verifies it. Transitions recheck before live. |
| Feed loading | Hid deterministic failures and three-option scored cards. | Also hides scored cards rejected by verification or marked invalidated or under review by editorial status. |

## Category-specific generation

`backend/scripts/content_gen/category_profiles.py` gives each of the 13 categories its own instructions, topic boundaries, topic clusters, suitable formats, quality standards, strong and weak examples, and diversity controls. Both English and Hindi generation prompts include the profile. Hindi prompts add guidance for natural, original Hindi.

## Inventory and capacity

| Setting | Existing | Proposed |
| --- | --- | --- |
| Minimum per category-language pool | 6 | 12 |
| Target per category-language pool | 12 | 24 |
| Maximum per category-language pool | 24 | 48 |
| Batch per generation call | 4 | Up to 8 |
| Model-call budget per run | 12 | 26, covering all 13 categories in both languages |
| Scheduled refresh | Every 4 hours | Every 2 hours |
| Refill trigger | Mostly below minimum | Below target |
| Cooldown for below-target refill | 4 hours | 2 hours |

Stored policy rows remain 6, 12, and 24. The proposed targets require an editorial update to `content_category_policies` during production activation. Pools may remain below target when candidates fail verification or quality checks.

## Why daily content finished quickly

- The feed served only cards that started within the last 24 hours. Older cards that were still live, unexpired, and unseen were left out. They now follow the fresh batch.
- The mobile app inserted the caught-up marker after the fresh stretch, before older unplayed cards, and could insert it while another page could still load. The marker now follows all unplayed moments and is omitted while more pages can load.
- Replenishment treated pools between the minimum and the target as healthy.
- Seen and answered cards and repeated concepts are suppressed for each user. Selected interests limit trivia and polls to those categories.
- Three-option scored cards and rejected cards are hidden.
- Hindi math-puzzles, Hindi maths, and Hindi word-puzzles had no active live cards in the export.
- Live knowledge cards had no stored verification data or source references.

## Existing content audit

The audit used the read-only export from 22 December 2026. No production rows were changed.

Live scored cards: 118. Verification result: 29 verified, 63 review required because evidence is missing, 26 rejected.

Confirmed incorrect or broken live cards, rejected by the gate and hidden from the feed:

- `5b64a7ab-1f0d-4cb0-957f-c232f01291b0`: 1st T20I 102 runs, marked Shreyas Iyer.
- `c9323400-6dc4-448a-b8ef-cee2a8cd7def`: highest runs in the match, marked श्रेयरस अय्यर.
- `bb648baa-a63a-400b-a208-bc1b02558a90`: highest box office, marked बाहुबली while दंगल is an option.
- `c1e9d238-11d6-4a52-b047-c73d0c1dfbd6`: fastest goal, marked मैथियस ब्लेज़क.
- `5e57f11b-6d44-44a1-baa6-57560ba2d80b`: 150 − 40, marked ₹100.
- `c1c45c7f-a383-4994-be13-13d3c57cb764`: odd one out among four cubes.
- `d766c987-0e79-4e3d-8a54-b280ca1590be`, `592475ca-d120-4bea-8647-66f43c0c2b2b`: anagram letters do not form the answer.
- `ae389a5f-4f14-4e80-bc93-02634de00064`: anagram with another option using the same letters.
- `bc8e396f-ddca-40cf-bb29-91d677490791`: calls the actor Karan Singh Grover a character.

Ambiguous, duplicate, or generic live cards, rejected by the gate:

- `11060213-c19a-4fed-be1d-841a6f6ba152`, `0a9f85e0-f296-4621-97b2-48155c239ba2`, `f9614d65-118f-4d87-95f1-18729f90d867`, `787daa90-f2db-451b-aa68-5ea21c01e648`, `660c78e7-2571-458d-9eb8-71c5d1693ed0`, `25828548-efb3-443f-a4a3-85edc59a7e87`, `6d39433a-209c-4de5-b792-f867e3cbf69e`
- Duplicate options: `31449122-7eda-4a18-ac93-1c9a80f7fe81`, `bb12ed2a-2557-42e4-80af-7c3935844d24`
- Riddles with more than one fitting option: `197a26f6-c4c9-42ad-bb8c-726b071745ac`, `4f99701b-e6ea-48bc-8d93-9c030895fe10`
- Definition-style filler: `0acc72d1-8a62-4819-96c7-9ab93b0ca0e4`, `14e8ab5b-eb4e-4325-91f1-f0b5e1527497`, `e42497de-dbc1-4496-b421-22e087ff0b84`, `69457262-f091-4963-9624-b1d5e397634c`, `f30d43d1-a109-4481-9319-b04dcb868c22`

Live scored cards that need evidence review include the conflicting butter chicken origins `43cfaa40-b488-4a32-a893-4ad7218b824d` and `473660df-2c55-4a19-9f48-dc76f38d9a7b`, the unsupported dialogue questions `1e0e13c0-521e-449f-a584-5c1d48cac38c`, `a9d50907-3af7-4262-8a55-085150540884`, and `0aed3cd2-85e0-4e70-aeab-2d3433a36739`, and the Premier League titles question `ed94b8fd-0486-4fe7-8f4e-8e346126c0cc`. These remain visible until editors retire them or add evidence.

Fact-or-Fake: all 170 approved items, 85 English and 85 Hindi, match curated evidence with correct truth labels.

Emoji-guess: 366 items. Four need review because the accepted alternative “Ronaldo” or “रोनाल्डो” belongs to two different players: `ef.r9`, `ef.ronaldo`, `ef.r9.hi`, and `ef.ronaldo.hi`.

## Database

No schema change is required. Verification records use the existing JSON fields `moments.quality_details` and `content_items.source`, and held candidates use `generation_rejections`.

## Production activation

1. Review and commit the working-tree changes. The scheduled workflow runs the committed repository.
2. Deploy the backend so publication, transition, CMS, import, and feed checks are active.
3. Release the mobile app with the caught-up marker change.
4. Optionally update stored inventory policies to the proposed targets.
5. Retire or correct the rejected live cards and review the cards that lack evidence.
6. Import the updated emoji-football packs so the stored Ronaldo items receive the corrected alternatives.

## Follow-up review

### The 63 live scored cards previously marked review required

None of the 118 live scored cards in the export has a stored `verified`, `source-verified`, or `human-verified` label, and none has `last_verified_at`. Unsupported cards are therefore not recorded as verified.

After the follow-up checks, the 63 cards fall into these groups:

| Result | Count | Feed visibility | Plan |
| --- | ---: | --- | --- |
| Verified by curated evidence or calculation, four options | 18 | Visible | Keep. Record the evidence when editors next review the card. |
| Verified, three options | 9 | Hidden by the four-option rule | Add a fourth distinct option, or retire. |
| Rejected | 15 | Hidden | Retire. |
| Review required, three options | 11 | Hidden by the four-option rule | Retire, or rewrite with four options and evidence. |
| Review required, four options | 10 | Visible | Hold for editorial review. Add evidence to keep, or retire. |

Verified and visible: `27fafb05-8960-4d16-8ddb-ec25e99e6d29`, `b70b55e2-a1de-458e-b0fe-ed1cc50c2fe9`, `4d4deb7d-fa1d-4cfd-9565-1a2abafa616b`, `ed94b8fd-0486-4fe7-8f4e-8e346126c0cc`, `187a67ed-f1d4-4f8f-8eec-4af165c19a49`, `04468a80-7a9f-4d60-948a-87adf660b926`, `e2d9dbb1-bc16-4483-bd91-a0034cbdbafb`, `85d34108-39b6-4fce-a183-44ec9969638c`, `b69c8bd7-f2c2-4e33-95e3-11c3893b06f2`, `49208bae-6036-4174-b9af-cf716f8f331e`, `935461f6-0de6-4369-96ea-3639a18147e0`, `cd66e160-cce9-4f53-91bd-91542e166359`, `e563361a-e69a-41e4-8555-de9e11011780`, `b93c6fdd-a1c3-4f8e-b4f0-13508b9926c0`, `6db1811f-b268-477f-b82f-381140646df2`, `99eda70e-4414-4324-b254-b3d681540407`, `13041bc7-5a2e-459c-8780-186581f76ea5`, `b55cb056-84e5-467d-bc54-9c52e515d426`.

Verified but hidden because of three options: `158e5828-b279-47f7-8489-893f936f38d5`, `e0690f7b-4734-4f3f-9d5d-9f1cfa98bb93`, `b6da790f-699a-4299-bc75-d9f9208f2cb4`, `f759bcce-8fab-4820-acba-6a25487fc7d7`, `a926f835-6edf-46b7-9c68-5dbf3e5f41e9`, `1571b446-ad00-46be-8b55-167629851c9e`, `04390aad-4da6-4bf6-a18a-1507fb94d023`, `83cec7da-0ad0-4954-9441-2ac69728c7e1`, `51d4f165-609c-4fb9-a1aa-cb98ad2af285`.

Rejected, retire: `369733c7-1eec-48ec-af13-e3202cdbf62b`, `22dd6fab-4ee2-4c5b-abef-ebfcd4bc7b43`, `1e0e13c0-521e-449f-a584-5c1d48cac38c`, `43cfaa40-b488-4a32-a893-4ad7218b824d`, `473660df-2c55-4a19-9f48-dc76f38d9a7b`, `1cdf7db8-ae16-4feb-9d72-c38cdde34103`, `44dd9019-0cc5-402b-844d-95e38eae8f61`, `67eeebe6-c8a3-420f-b2f9-0a6d6555ebe6`, `c38b2dd3-eeeb-4803-9af3-e391f17a638f`, `a9d50907-3af7-4262-8a55-085150540884`, `c05a6343-ce71-4778-a76c-01ce408c0ca1`, `0aed3cd2-85e0-4e70-aeab-2d3433a36739`, `4eb5a701-defb-47eb-828f-0a539d7c5b41`, `4a97a42f-abce-4b4f-91b9-483f395a6db1`, `895313a0-2eac-4f38-8f9a-e77ab48dd051`.

Review required and hidden because of three options: `9d67b694-0dff-47ff-9ee8-c0a48f7977fa`, `51d446af-1670-4c99-8c7c-d2c38016b8e2`, `5f4c9107-d273-4b12-8188-4699142032fe`, `58568251-2780-4ff5-8776-75d7baf080de`, `a74850be-28d2-42a1-934d-8d52fd792916`, `13f0e2a3-028b-4706-bdfb-1227f382d799`, `c0319dc6-5562-413e-9408-bbd29f61152b`, `31f28222-2462-4407-b22a-e979651e9823`, `2fc2b32c-84e5-4113-9a68-6f37d5c5374c`, `58cf51ea-65ae-442a-b12d-77f7a318ca2f`, `fa58b793-8a6e-4a12-90a9-8860066e869d`.

Review required and visible, hold for editorial review: `ac7e75f9-e789-428f-98a3-d8323f94a23c`, `25ea1146-90ed-4fd1-9459-04d650f60c85`, `bd287e77-dd98-414f-b0f5-14c8480e519e`, `464b2de0-3fd5-4f70-b053-59169e2957e4`, `c0866884-6381-4f5d-bd6f-20eb332485d8`, `54c76897-36ca-42b0-bbf1-3e6a7ebd6016`, `48e43a84-4750-4e21-acaa-bbf9a01e9e4b`, `f759be19-5bce-407e-8173-8e82c20a7f78`, `faee3503-194a-4d8e-b01e-4b19624587df`, `ccbd16a9-7cc4-484f-8ffc-62c8bc307250`.

Across all 118 live scored cards, the current result is 56 verified, 21 review required, and 41 rejected.

Retirement changes production status, so it is left for an editor after deployment. The feed excludes rejected cards and three-option scored cards. Feed delivery also withholds scored cards whose verification is `review_required` or `pending_verification`, including the 10 visible review-required cards listed above. Remote content-pack delivery withholds game items that fail verification. Inventory uses the same delivery checks. The proposed production operations and IDs are listed in [PRODUCTION_CONTENT_OPERATIONS.md](PRODUCTION_CONTENT_OPERATIONS.md).

### Emoji-guess alternatives

The shared alternative “Ronaldo” was removed from `ef.ronaldo` and `ef.r9`. “CR7” remains for Cristiano Ronaldo, and “R9” and “Brazilian Ronaldo” remain for Ronaldo Nazário. In Hindi, “रोनाल्डो” was removed from `ef.ronaldo.hi` and `ef.r9.hi`. “CR7” and “R9” remain, and “ब्राज़ीलियाई रोनाल्डो” was added for Ronaldo Nazário. Each full answer remains accepted. All bundled emoji-guess items now pass verification.

The footballer identification items `footballer.ronaldo` and `footballer.ronaldo.hi` keep “Ronaldo” and “रोनाल्डो”, because that item type has only one Ronaldo.

### Brief template

`docs/content/maja-content-gen-prompts-csv/Brief_Templates.csv` now says “Shreyas Iyer scored 42” in its facts and opinion option. The score “102 off 43” remains only as an incorrect option in the challenge and quiz, where it is not marked correct.

### Hindi replenishment

The generation plan includes Hindi jobs for all 13 categories when those pools are empty. Hindi generation prompts include each category's profile and ask for original Hindi.

Inventory now excludes scored cards that the feed hides because they have three options or a rejected answer. Find-the-difference items are counted as memory-game inventory. They are filed under scene categories, so the memory-games pools previously appeared empty and could request text generation.

Showable live moments in the export, by category:

| Category | English | Hindi |
| --- | ---: | ---: |
| Bollywood | 15 | 10 |
| Mythology | 7 | 12 |
| TV Serials | 11 | 14 |
| Cricket | 7 | 9 |
| Indian Foods | 18 | 15 |
| Football | 18 | 18 |
| General Knowledge | 10 | 18 |
| K-pop | 10 | 9 |
| Boys-Girls | 28 | 20 |
| Math Puzzles | 6 | 0 |
| Memory Games | 0 moments; 16 find-the-difference items | 0 moments; 16 find-the-difference items |
| Word Puzzles | 3 | 0 |
| Maths | 7 | 0 |

Hindi math puzzles, word puzzles, and maths remain empty until generated candidates pass verification. Hindi arithmetic and calculation checks now verify expressions such as “₹500 का 20%” and “₹150 में से ₹40 घटाने”. Other Hindi factual questions still need cited evidence.

### Duplicate runs and model expenditure

- The workflow uses one concurrency group, so scheduled and manual workflow runs do not overlap.
- Claiming a generation plan takes a database advisory lock. A pool with a job that has been running for less than one hour is skipped.
- The refresh rejects a plan that contains the same category and language twice.
- If the previous attempt for a pool published nothing, the pool waits 110 minutes before another attempt. This prevents repeated spending on candidates that fail verification.
- Below-target cooldowns allow the next two-hour scheduled run.

### Model cost

The figures below are estimates based on $0.01 per model call. They are not billing records. The generation-run table records one model call and $0.01 per job, even when a job makes more calls.

| Estimate | Calls | Estimated cost |
| --- | ---: | ---: |
| Generation calls at the maximum, 12 runs × 26 jobs | 312 per day | $3.12 per day |
| Including one refill call and one model fact-check call per job | up to 936 per day | up to $9.36 per day |
| Previous limit, 6 runs × 12 jobs, generation only | 72 per day | $0.72 per day |

Actual spending depends on how many pools need content and whether candidates pass. Check the OpenAI usage dashboard for actual billing.

### Publication gate and scheduled workflow

The scheduled workflow runs `scripts/refresh_feed_content.py`. That script claims jobs from `/v1/admin/content/generation-plan`, sends generated cards with their evidence to `POST /v1/admin/moments`, and moves them through `/transition` to ready and live. Creation runs the publication verification gate, and each transition checks verification again. Candidates that fail are held or rejected, and the job is recorded as partial or failed.

Deploy the backend before or together with the workflow change. If the new workflow runs against an older backend, the older backend ignores the evidence field and does not apply the new publication gate.
