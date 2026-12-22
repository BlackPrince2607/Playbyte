# Coin economy

The server owns every balance change. Each credit and debit is written to `coin_ledger` with an idempotency key, and the balance cannot go below zero.

## Gain

| Source | Amount | Limit |
| --- | --- | --- |
| Welcome grant | 20 | Once per account |
| Daily streak | 5 on day 1, +1 per extra day | 15 per day |
| Streak milestones | Day 7: 10, day 30: 25, day 100: 50 | Once each while that streak is alive |
| Completed game | 3 | 5 rewarded games per day |
| Poll or trivia answer | 1, plus 1 when the answer is correct | 5 rewarded answers per day |
| Verified coin pack | Pack amount | Store transaction is credited once |

A signed-in player who reaches every daily cap earns at most 15 + 15 + 10 = **40 coins per day**, before milestone bonuses. Guests do not earn coins.

Daily games and friend challenges use the same completed-game grant. There is no separate duel or daily-challenge coin payout.

## Loss

| Use | Cost |
| --- | --- |
| Hint (`clue`) | 10 |
| 50/50 | 10 |
| Word-search reveal | 10 |
| Maze path, spot-difference reveal, connect-dots reveal | 20 |
| Streak freeze | 40 | One held freeze at a time; covers one missed day bought in advance |

Every hint spends its listed price. There is no free daily hint. Hint and 50/50 confirmation pop-ups show these prices. The same pop-ups are used in the feed and in full-screen games. If the balance is too low, the insufficient-coins pop-up shows the balance and the required amount. A hint is charged only while that hint can still be applied to the live round.

There is no coin charge for answering, losing, or missing a streak. A missed streak cannot be bought back after the daily claim; a freeze only protects a future missed day.

## Control

- Tune rates only in `backend/app/modules/economy/rules.py`, and keep `apps/mobile/src/lib/economy.ts` display prices in sync.
- Keep daily caps on games and polls so replay cannot farm coins.
- Keep purchases behind store verification.
- Existing balances are not reduced when rates change; only future gains and spends use the new rates.
