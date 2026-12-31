# Stitch → Maja mobile screen map

**Project:** PLAY Social Play Platform (`projects/14973883405125719991`)  
**Source:** Stitch MCP + exports in `html/` and `screenshots/`  
**Nav (Stitch-exact):** Feed · Compete · Friends · Vault

| Stitch screen | RN route / component | API / behavior | Fidelity notes |
|---------------|---------------------|----------------|----------------|
| Welcome to PLAY - Refined | `WelcomeScreen` | First launch | Floating cards + CTAs |
| PLAY - Get Started (Refined) | `GetStartedScreen` | → language / games | Live Now carousel + invite CTA |
| Choose Your Language - PLAY | `LanguageScreen` | Locale persist | Language grid |
| Choose Your Interests - PLAY | `InterestsScreen` | `PUT /v1/me/interests` | 2-col cards. At least one category is required before Continue / Save. Feed moments and question games stay inside the saved picks. |
| PLAY - Refined Game Feed Layout | `FeedScreen` + `MomentFeedPage` | `GET /v1/feed` | Card shell + action rail. Feed wordmark removed so small screens keep a full unclipped card. Trailer polls keep this shell and add an in-card video. New moments come first. When those finish, `CaughtUpFeedPage` shows the caught-up tick, then cards this viewer skipped or saw and has not answered, labelled Seen. Games can still continue. |
| **Maja - Image Guess Poll (TikTok-Style Feed)** (`62082700…`) / **Maja - Guess the Cricket Player Quiz** | `MomentFeedPage` with images | `GET /v1/feed` | Question, then a full-width picture (16px corners, faint white border), then answers. New photos use a 16:9 frame. Older 2.4:1 photos keep their stored shape so edge subjects stay visible. Existing `feedCard` type and `feedSpec` colors are kept. |
| PLAY - Social Poll Results | `MomentFeedPage` answered | respond + result poll | FriendChoiceStrip + % bars |
| PLAY - Refined Trivia Quiz Feed | `MomentFeedPage` quiz | same | Quiz tags / correct states |
| PLAY - Speed Puzzle Feed | `GameIntroPage` + inline `GuessFeedPage` | `/v1/games/:key/plays` | Same action rail as moment cards (like, comment, share, challenge) |
| **Maja - Emoji Songs Quiz (Redesigned)** (`4b7e978d…`) | inline `GuessFeedPage` + `QuizView` | `/v1/games/:key/plays` | HUD pill + SCORE, left-aligned options, one-line Hint / 50/50 / Rules chips. Feed cards share `FEED_CHROME` edges with polls. Feed quiz styling follows the purple tech spec: Space Grotesk, screen `#1A0F2E`, card `#241740`, wells `#2C1D4D`, 24px card radius, inline engagement counts. |
| **Maja - Emoji Songs Quiz: 50/50 / Hint / Rules / Insufficient Coins** | `FeedPlayModal` | wallet `spendHint` | Confirm before spending, in the feed and in full-screen games. Hint and 50/50 cost 10 coins, and every hint deducts its price from the coin balance. |
| **1. First-Time Streak Pledge (Pop-up)** | `StreakPledgeModal` | local 7 / 21 day pledge | Offered once, including when closed. After it closes, the daily streak popup can follow. No backend challenge rewards. |
| **2. Active Streak Dashboard (Clean)** / **2b. Streak Lost Dashboard (Clean)** | `StreakScreen` | local streak days + freeze | Flame count, weekly goal, Monday-start month calendar, legend, Rewards. Lost state shows Repair Streak. Help opens How Streaks Work. Opened as a screen with the back button. The design's Home / Streaks / Rewards / Profile bottom bar is omitted. |
| **7. Rewards Screen** | `RewardsScreen` | streak milestone coin bonuses (days 7, 30, 100) | Opened from Rewards on the streak screen, with the back button returning to the streak screen. The design's bottom bar is omitted. Milestone cards show the coin bonuses the economy pays. Coupon and T-shirt rewards from the design are not offered. |
| **5. Streak Lost & Repair** | `StreakScreen` repair view | `POST /v1/me/streak/repair` | Restores the streak lost earlier that day for 50 coins. The missed day is marked Repaired on the calendar. Requires migration `0023_streak_repair.sql`. |
| **10. How Streaks Work (Bottom Sheet)** | `StreakScreen` help sheet | local explanation | Opened from the help icon. |
| **11a / 11b Daily Launch streak pop-ups** | `StreakLaunchModal` | streak claim + freeze | Shown on the first open of each local day, including after the first-time pledge. Reopening later the same day does not show it again. Missed CTA restores the lost streak for 50 coins through `POST /v1/me/streak/repair`. |
| PLAY - Post-Game Result | `PostGameResultScreen` | submitPlay percentile | XP/session tiles remapped (no public XP API) |
| PLAY - Live Now (Refined) | `LiveNowScreen` (Compete) | feed moments | MajorityChip + compact avatars |
| PLAY - Friends & Leaderboard | `FriendsScreen` | friends APIs | Live strip + invite + embedded ranks |
| PLAY - Leaderboard | `LeaderboardScreen` | friends-scoped UI | No public geo ranks API |
| PLAY - Notifications | `NotificationsScreen` | notification-preferences | Prefs chrome (no inbox API) |
| PLAY - Settings | `SettingsScreen` (Vault) | me / privacy / prefs | Stitch section cards |
| **Maja - Daily Arena Game Selection** (`a359a168…` / `b85d6421…`) | `DailyCategoriesScreen` | `GET /v1/leaderboards/daily` | Scrolling challenge list; Play vs Completed+#rank. Quiz / trivia / emoji categories only (no maze, tap, arcade). Boards reset together at midnight Asia/Kolkata. |
| **Maja - Daily Challenge Leaderboard** (`07acc8c8…`) | `DailyGameBoardScreen` | `GET /v1/leaderboards/daily/:gameKey` | Your Scorecard + Today’s Leaderboard; next-game CTA |
| **Maja - Daily Arena (Redesigned)** (`7809cf38…`) | `DailyCompeteScreen` / flow home | daily summary | Entry chrome for Daily Arena. Category orbs scroll horizontally so extra quiz categories still fit. |
| **Maja - Daily Arena** (`c634e980…`) | `DailyCompeteScreen` (alt) | daily summary | Earlier Arena home variant |
| **Maja - Daily Challenge Play (Pair It)** (`3fc3daa8…`) | daily play shell | `/v1/games/:key/plays` + daily flag | In-challenge chrome for Pair It–style runs |
| **Maja - Game Result Screen (Redesigned)** (`b954b27d…`) | `PostGameResultScreen` (home / feed play) | share + Play Again / Next Game / Challenge | Daily finishes still land on the Daily Challenge Leaderboard scorecard |

## Intentional deviations (API honesty)
- No likes/comments/XP economy / India geo ranks / notification inbox / per-question quiz timers.
- Heart / Chat on ActionRail labeled **Soon** (disabled) until likes/comments APIs exist.
- Share sends a branded card image plus caption and the Play Store link. Each poll or quiz gets its own small share card with that prompt and options; if that snapshot fails after an answer, moments fall back to `POST /v1/moments/{id}/share-card`. Game feed cards snapshot the game card. Post-game uses `POST /v1/games/{key}/plays/{playId}/share-card` (text fallback if unsaved). Game likes and comments use `/v1/games/{key}/like` and `/v1/games/{key}/comments`. No fake “Challenge” duel.
- Friend strips show real friend choices only; response totals are labeled as responses, not extra friends.
- Leaderboard / invite UIs do not invent ranks or player counts.
- Language preference is device-local; UI remains English until localization ships.
- Notification toggles save preferences only — push delivery and inbox are deferred.
- Feed drops the top Maja wordmark so each card can use the full column under the status bar.
- Stitch has no design for image answer options. Two-image cards fill each tile edge to edge with the photo, and stack the pair as full-width rows on tall screens where that shows a larger uncropped photo. Credits sit on or under the photos.
- Feed hint chips spend real coins instead of the mock 10-coin / −3 score labels.
- A missed streak can be restored on the day it was lost for 50 coins. A freeze bought separately still covers one future missed day.
- Deferred contracts: `docs/api-deferred-stitch.md`. Security: `docs/security-supabase-posture.md`.
