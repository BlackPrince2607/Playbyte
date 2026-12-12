# Stitch → Maja mobile screen map

**Project:** PLAY Social Play Platform (`projects/14973883405125719991`)  
**Source:** Stitch MCP + exports in `html/` and `screenshots/`  
**Nav (Stitch-exact):** Feed · Compete · Friends · Vault

| Stitch screen | RN route / component | API / behavior | Fidelity notes |
|---------------|---------------------|----------------|----------------|
| Welcome to PLAY - Refined | `WelcomeScreen` | First launch | Floating cards + CTAs |
| PLAY - Get Started (Refined) | `GetStartedScreen` | → language / games | Live Now carousel + invite CTA |
| Choose Your Language - PLAY | `LanguageScreen` | Locale persist | Language grid |
| Choose Your Interests - PLAY | `InterestsScreen` | `PUT /v1/me/interests` | 2-col cards |
| PLAY - Refined Game Feed Layout | `FeedScreen` + `MomentFeedPage` | `GET /v1/feed` | Card shell + action rail |
| PLAY - Social Poll Results | `MomentFeedPage` answered | respond + result poll | FriendChoiceStrip + % bars |
| PLAY - Refined Trivia Quiz Feed | `MomentFeedPage` quiz | same | Quiz tags / correct states |
| PLAY - Speed Puzzle Feed | `GameIntroPage` + inline `GuessFeedPage` | `/v1/games/:key/plays` | Same action rail as moment cards (like, comment, share, challenge) |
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
- Deferred contracts: `docs/api-deferred-stitch.md`. Security: `docs/security-supabase-posture.md`.
