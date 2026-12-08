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
- On sign-in, app requests permission (incl. Android 13+ `POST_NOTIFICATIONS`), calls `messaging().getToken()`, then `POST /v1/me/push-tokens`
- On sign-out, app `DELETE /v1/me/push-tokens` and clears the native token
- Requires a **new EAS native build** after adding the plugins / `google-services.json`

## Product fan-out (worker)

| Event | Trigger | Pref |
|-------|---------|------|
| `moment.live` | Moment transitions to live | `live_now` (users interested in the category) |
| `response.created` → friend activity | Signed-in user answers a moment | `friend_activity` |
| `response.created` → trending | ≥10 joins in the last minute | `trending` |
| `notification.friend_request` | New friend request | `friend_activity` |

Daily cap: 3 remote pushes per user (UTC day). Deduped by `notification_deliveries (user_id, event_key)`.

## Railway (required)

Set these on **both** the API service and the Worker service:

```text
FCM_PROJECT_ID=maja-b8d59
FCM_SERVICE_ACCOUNT_JSON={"type":"service_account","project_id":"maja-b8d59",...}
```

Notes:

1. Prefer the **raw JSON string** as the Railway variable value (not a file path — Railway has no local file).
2. Paste the full service-account JSON from Firebase Console → Project settings → Service accounts → Generate new private key.
3. Redeploy **API** and **Worker** after setting the vars so the process picks them up.
4. Confirm the Worker is running (`python -m worker.main`) — product pushes are sent from the outbox worker, not the API request path (except admin smoke test).

## Backend (local)

```bash
FCM_PROJECT_ID=maja-b8d59
FCM_SERVICE_ACCOUNT_JSON=/absolute/path/to/serviceAccount.json
# or paste the raw JSON string
```

Smoke test (admin key):

```bash
curl -X POST "$API/v1/admin/push/test" \
  -H "X-Admin-Key: $ADMIN_API_KEY" \
  -H "Content-Type: application/json" \
  -d '{"token":"<fcm-device-token>","title":"MAJA","body":"Hello from FCM"}'
```

Or send to all stored tokens for a user: `{"userId":"<uuid>", ...}`.

After deploy, `POST /v1/admin/push/test` must not 404. If it returns `503 fcm_not_configured`, the Railway env vars are missing or malformed.
