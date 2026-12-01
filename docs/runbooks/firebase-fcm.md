# Firebase Cloud Messaging (native FCM)

MAJA uses **Firebase Cloud Messaging HTTP v1** directly — not Expo Push.

## Assets

| Asset | Where |
|-------|--------|
| Firebase project | `maja-b8d59` |
| Android package | `app.maja.mobile` |
| Client config | `apps/mobile/google-services.json` |
| Server key | `FCM_SERVICE_ACCOUNT_JSON` (path or raw JSON). Never commit `*-firebase-adminsdk-*.json`. |

## Mobile

- `@react-native-firebase/app` + `@react-native-firebase/messaging`
- On sign-in, app requests permission, calls `messaging().getToken()`, then `POST /v1/me/push-tokens`
- Requires a **new EAS native build** after adding the plugins / `google-services.json`

## Backend

Env:

```bash
FCM_PROJECT_ID=maja-b8d59
FCM_SERVICE_ACCOUNT_JSON=/absolute/path/to/serviceAccount.json
```

Smoke test (admin key):

```bash
curl -X POST "$API/v1/admin/push/test" \
  -H "X-Admin-Key: $ADMIN_API_KEY" \
  -H "Content-Type: application/json" \
  -d '{"token":"<fcm-device-token>","title":"MAJA","body":"Hello from FCM"}'
```

Or send to all stored tokens for a user: `{"userId":"<uuid>", ...}`.
