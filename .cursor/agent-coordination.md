# Agent coordination board

Shared checkout: `D:\Play`, branch `main`. All lanes work on the same uncommitted tree.
Rules for every agent: `.cursor/rules/multi-agent-coordination.mdc`.

## Lanes and file ownership

| Lane | Owns | Coordinate before touching |
| --- | --- | --- |
| Feed typography and quiz card layout | `apps/mobile/src/theme/typography.ts`, `apps/mobile/src/lib/promptSize.ts`, `apps/mobile/src/lib/feedLayout.ts`, `apps/mobile/src/components/AnswerButton.tsx`, `apps/mobile/src/game/engines/quiz/ui/QuizView.tsx`, `.cursor/rules/feed-card-typography.mdc` | `GuessFeedPage.tsx`, `kit.tsx`, `GameHost.tsx` |
| Overlapping answer options | Option layout inside quiz and choice views | Same quiz files as the typography lane; one lane edits `QuizView.tsx` at a time |
| Coin economy and hint payments | `backend/app/modules/economy/**`, `backend/app/api/v1/economy.py`, `backend/tests/test_economy.py`, `apps/mobile/src/lib/economy.ts`, `apps/mobile/src/lib/economy.test.ts`, `apps/mobile/src/lib/walletApi.ts`, `apps/mobile/src/components/WalletSheet.tsx`, `apps/mobile/src/components/HintCoinModals.tsx`, `docs/economy.md` | Hint calls in `GuessFeedPage.tsx` and `GameHost.tsx` |
| Streak UI | `apps/mobile/src/screens/feed/StreakScreen.tsx`, `apps/mobile/src/components/StreakLaunchModal.tsx`, `apps/mobile/src/components/StreakPledgeModal.tsx`, `apps/mobile/src/lib/streakCalendar.ts`, `supabase/migrations/0023_streak_repair.sql` | Streak coin values belong to the economy lane |
| Shared screen background | Background color and decorative glows in `apps/mobile/src/screens/battle/**`, `apps/mobile/src/screens/daily/**`, `apps/mobile/src/screens/friends/**`, `apps/mobile/src/screens/profile/**` | `apps/mobile/src/theme/colors.ts` (`feedSpec`) |
| Lane Dash and maze controls | `apps/mobile/src/game/engines/lane-dash/**`, `apps/mobile/src/game/engines/maze/**` | `GuessFeedPage.tsx` preview timing |
| Feed content, interests, and generation | `backend/app/modules/feed/**`, `backend/app/modules/content/**`, `backend/scripts/content_gen/**`, `backend/tests/test_feed.py`, `backend/tests/test_content_gen.py`, `apps/mobile/src/lib/feedInterests.ts`, `apps/mobile/src/lib/feedCache.ts`, `apps/mobile/src/game/content/**` | Content selection in game engines |
| Editorial CMS | `apps/admin/**`, `backend/app/modules/cms/**`, `backend/app/api/v1/admin_cms.py`, `docs/content/EDITORIAL_CMS.md` | Local API on port 8000 and CMS on port 3100 |
| Release builds | APK/AAB output and version numbers in `apps/mobile/package.json` and app config | Run one build at a time, after the other lanes stop editing mobile source |

## Shared-file procedure

For a shared file listed in the coordination rule, change only the lines needed for your lane. Re-read the file after saving.

## Integration order

1. Let active lanes finish their current edits.
2. Run mobile type checks and unit tests, then backend tests.
3. Build one release APK from the combined tree.
4. Commit only when the user asks.
