# Android 1.0.11 (versionCode 19): image credits release prep

## Why a new build is needed

- The latest local release, `maja-1.0.10-vc18-release.apk` (`app.maja.mobile`, 25 Dec 2026), has no image credit support. Its bundle does not contain `X-Image-Credits`, `moment-image` or `licenseUrl`.
- Credit support landed on 30 Dec 2026 in PR #14 (`0cb0c5b`). `0da5e05` makes the API withhold images that require attribution unless the request sends `X-Image-Credits: 1`. Older builds therefore get those cards without the images.
- The app has no `expo-updates` or OTA channel, so the fix only reaches users through a new store build. All mobile changes since 1.0.10 are JavaScript; no native dependencies were added.

## Version

| | Last built | Next release |
| --- | --- | --- |
| `expo.version` in `apps/mobile/app.json` | 1.0.10 | 1.0.11 |
| `expo.android.versionCode` in `apps/mobile/app.json` | 18 | 19 |
| `version` in `apps/mobile/package.json` | 1.0.10 | 1.0.11 |

`apps/mobile/eas.json` sets `appVersionSource: "local"` and `autoIncrement: false`, so EAS uses these values as written. `docs/game-sdk/deployment.md` is out of date where it says the version code auto-increments.

A changed native version also makes `src/lib/appUpgrade.ts` clear the cached feed from 1.0.10, which was fetched without licensed images.

## Before building

1. Confirm the deployed API includes `0da5e05`. No migration or backend change is needed for this release.
2. In Play Console, confirm the highest uploaded version code is 18. If it is 19 or higher, raise `versionCode` above it.
3. Commit the changes and build from a clean checkout. `git status --short` should be empty.
4. Use Node 22 (as CI does for mobile) and the pinned pnpm 10. Newer pnpm ignores the `pnpm.overrides` in the root `package.json`.
5. Run the checks from the repo root:

   ```bash
   pnpm install --frozen-lockfile
   pnpm --filter @maja/mobile typecheck
   pnpm --filter @maja/mobile test
   pnpm --filter @maja/admin typecheck
   pnpm --filter @maja/admin lint
   pnpm --filter @maja/admin test
   node scripts/verify-release.mjs
   ```

   `verify-release.mjs` runs the Android size check and `pnpm audit --audit-level=high`. It does not run tests or check the version.
6. Confirm the resolved config reports `1.0.11` and `19`: `cd apps/mobile && npx expo config --type public`.

## Build

Run from `apps/mobile` with EAS CLI 16 or later. Keep the existing signing credentials.

```bash
eas build --profile production-apk --platform android   # APK for device testing
eas build --profile production --platform android       # AAB for Play
```

- Use the EAS profiles. They supply `EXPO_PUBLIC_API_URL`, Supabase, Google sign-in and Meta SDK values. `app.config.js` silently drops invite links and the Meta SDK when those values are missing.
- For a local Gradle build, export the `production` env from `eas.json` first and regenerate `apps/mobile/android/`. An existing prebuild keeps `versionCode 18`.
- Check that the APK bundle contains the credit code:

  ```bash
  python -c "import sys,zipfile,json; z=zipfile.ZipFile(sys.argv[1]); c=json.loads(z.read('assets/app.config')); b=z.read('assets/index.android.bundle'); print(c['version'], c['android']['versionCode'], all(s in b for s in (b'X-Image-Credits', b'moment-image-credit')))" app.apk
  ```

  Expect `1.0.11 19 True`.

## Device checks

Layout and credits were validated in a browser harness only. Check on a real device or emulator, including one small screen (about 320x640):

- [ ] Upgrade over 1.0.10: the session survives and the feed reloads with licensed images.
- [ ] A card with a licensed prompt image shows author and licence on the image.
- [ ] A two-image card shows both images at the same size when one name wraps, before and after answering.
- [ ] Two-image cards fill their tiles edge to edge. On a tall phone the pair stacks as rows and the vote bar shows beside each photo.
- [ ] On a short phone, a wrong answer on a four-answer picture card leaves the last answer fully visible.
- [ ] Tapping a credit opens the credits sheet. "View source" and "View licence" open the browser. Back and Done close the sheet.
- [ ] A long author name is shortened and the licence stays visible.
- [ ] Hindi and large system font sizes keep the card and sheet usable.
- [ ] TalkBack reads the credit and can open the sheet.
- [ ] Sharing a card with licensed images produces a poster without those images.
- [ ] Google sign-in, push notifications and invite links still work.

## Rollout

1. Upload the AAB to internal testing, then roll out in stages.
2. Deploy the admin app so the CMS preview matches the new layout and shows credits on the review page.
3. After full rollout, optionally set `ANDROID_LATEST_VERSION_CODE=19` and `ANDROID_LATEST_VERSION=1.0.11`. The app does not currently act on these.
4. `ANDROID_MIN_VERSION_CODE=19` forces every older install to update. This is optional because the API already withholds licensed images from older builds. Only set it once 19 is available to all users.

To roll back, halt the Play rollout. Reinstalling older code needs a new build with a higher version code.

## Known limits

- Images stored without metadata show no credit.
- Optional prompt images are hidden on very short screens when they do not fit.
- Share posters leave out images that require attribution.
- Photos generated before `contentWidth` was recorded keep their stored 2.4:1 shape, including any baked-in side bars.
