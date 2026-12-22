# Content freshness audit

Read-only audit of stored feed cards and game items on 20 December 2026. No content was deleted, archived, or invalidated. Per-card recommendations are in [freshness-audit.json](freshness-audit.json).

## Earlier snapshot

The earlier check found 426 live feed cards, all created on 20 December 2026. Of those, 132 had the same prompt in an earlier record.

## Current live feed cards

The scheduled refresh continued after that check. At audit time there were **666** cards with stored status `live`, all created on 20 December 2026.

| Finding | Count |
| --- | ---: |
| Live cards | 666 |
| Cards whose concept appeared in an earlier record | 418 |
| Cards whose concept is new | 248 |
| Live cards with no `content_concept_id` | 666 |
| Live cards with no topic | 666 |
| Live cards with no quality score | 666 |
| Live cards with no content class | 666 |
| Live cards whose card expiry has passed | 272 |
| English live cards | 395 |
| Hindi live cards | 271 |

The earlier occurrence of reused concepts dates from September 2026 for 1 card, October 2026 for 69, November 2026 for 235, and December 2026 for 113.

Examples of older prompts recreated as new live records:

- “Theatre or OTT tonight?”, concept first seen on 20 September 2026
- “Concert tickets sold out - which meme are you?”, concept first seen on 1 October 2026
- “Sudden monsoon on your commute?”, concept first seen on 1 October 2026
- “Is AC season your personality?”, concept first seen on 1 October 2026
- “DRS - review or trust the call?”, concept first seen on 1 October 2026
- “Chai vs coffee - pick a side (visually).”, concept first seen on 1 October 2026

A reworded equivalent was also found: “How do you prefer to watch films? In-theatre or Streaming at home?”, whose matching concept was first seen on 1 October 2026. That card’s expiry has passed.

The most common content types among live cards are `what_would_you_do` (57), `who_is_right` (40), `social_debate` (38), `unpopular_opinion` (36), and `who` (31).

### Recommendations for live cards

| Recommendation | Count | Meaning |
| --- | ---: | --- |
| Reusable | 46 | New concept, still valid, eligible for users who have not seen it |
| Manual review | 348 | Reused concept, repeated concept, or missing verification metadata |
| Retire | 272 | Stored as live, but the card expiry has passed |

Missing topic, concept, and quality metadata means global validity can only use the card status and expiry that are stored. These cards are listed for review and were not changed.

## Later live snapshot

The scheduled refresh continued after the 666-card audit. A later read on the same day found **337** cards with stored status `live`, all created on 20 December 2026 between 10:12 and 10:33 UTC. None of those cards had passed its own expiry.

| Finding | Count |
| --- | ---: |
| Live cards | 337 |
| Cards whose concept appeared in an earlier record | 203 |
| Cards with the same normalized prompt in an earlier record of the same language | 86 |
| Cards whose concept is new | 134 |
| Live cards with no `content_concept_id`, topic, or quality score | 337 |
| English live cards that reuse an earlier concept | 132 |
| Hindi live cards that reuse an earlier concept | 71 |
| Recommended reusable | 46 |
| Recommended for manual review | 291 |

The earlier occurrence of the 203 reused concepts dates from September 2026 for 1 card, October 2026 for 30, November 2026 for 122, and December 2026 for 50.

“Theatre or OTT tonight?” is live again, created on 20 December 2026. Its concept was first seen on 20 September 2026, and the concept has 184 records. Other heavily repeated live prompts include “Is this your weekend plan?” (133 records, first seen 1 October 2026) and “Chai vs coffee - pick a side (visually).” (110 records, first seen 1 October 2026).

Among the reused live cards, the most common content types are `what_would_you_do` (18), `social_debate` (11), `poll` (10), and `unpopular_opinion` (10).

No content was deleted, archived, or invalidated.

## Approved game items

There are **1,176** approved game items, created between 30 September and 9 December 2026.

| Finding | Count |
| --- | ---: |
| Approved game items | 1,176 |
| Items with no `content_concept_id` | 1,176 |
| Items with an expiry date | 0 |
| Hindi items that share an item identity with an earlier English item | 406 |
| Items recommended as reusable for users who have not seen them | 1,176 |

Each game item has one counterpart in the other language, linked by the item ID with the `.hi` suffix. Those language pairs are equivalent concepts for per-user suppression. They are not treated as duplicate inventory to remove.

`content_item_exposures` contained no rows at audit time. `moment_views` also contained no rows. Recorded answers in `responses` numbered 1,227 across 1,010 moments, and game events can identify some answered game items.
