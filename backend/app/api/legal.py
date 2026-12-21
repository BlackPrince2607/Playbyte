"""Public privacy policy and account-deletion pages.

These are served by the API because https://admin.maja.app is a separate portal and
does not host the MAJA legal pages. Store listings can link to:

    https://majaa-production.up.railway.app/data-deletion
    https://majaa-production.up.railway.app/privacy
"""

from fastapi import APIRouter
from fastapi.responses import HTMLResponse, RedirectResponse

router = APIRouter(tags=["legal"])

PRIVACY_EMAIL = "privacy@maja.app"
POLICY_UPDATED = "December 21, 2026"

_STYLE = """
body{margin:0;background:#150E2B;color:#F6F1FF;font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif;line-height:1.6}
header,footer{border-color:#3B2D6B}
header{border-bottom:1px solid #3B2D6B}
footer{border-top:1px solid #3B2D6B;margin-top:48px}
.bar,main,footer nav{max-width:760px;margin:0 auto;padding:20px 24px}
.logo{font-size:24px;font-weight:800;letter-spacing:1px;color:#FF4D8D;text-decoration:none}
h1{font-size:32px;line-height:1.2;margin:24px 0 4px}
h2{font-size:21px;margin:32px 0 8px}
p,li{color:#E9E1FF}
.updated{color:#B9A9E6;font-size:12px;letter-spacing:.08em;text-transform:uppercase;margin:0}
a{color:#FF4D8D}
footer nav{display:flex;gap:24px}
footer a{color:#B9A9E6}
ol,ul{padding-left:22px}
li{margin:6px 0}
"""


def _page(title: str, heading: str, body: str) -> str:
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{title}</title>
<meta name="description" content="{heading} for the MAJA app.">
<style>{_STYLE}</style>
</head><body>
<header><div class="bar"><a class="logo" href="/privacy">MAJA</a></div></header>
<main>
<h1>{heading}</h1>
<p class="updated">Last updated {POLICY_UPDATED}</p>
{body}
</main>
<footer><nav>
<a href="/privacy">Privacy Policy</a>
<a href="/data-deletion">Delete your account</a>
</nav></footer>
</body></html>"""


_DELETION_BODY = f"""
<p>You can ask us to delete your MAJA account and its data at any time, either from inside the app
or by email. Both options are free. This page is for the MAJA mobile app (Android package
<code>app.maja.mobile</code>), operated by MAJA.</p>

<h2>Option 1: delete your account in the app</h2>
<ol>
  <li>Open MAJA and make sure you are signed in to the account you want to delete.</li>
  <li>Tap the <strong>Vault</strong> tab at the bottom of the screen.</li>
  <li>Scroll to the <strong>Your data</strong> section.</li>
  <li>Tap <strong>Delete account</strong>.</li>
  <li>Tap <strong>Delete</strong> to confirm.</li>
</ol>
<p>You are signed out, and your account and data are then deleted automatically. If you want a copy
first, tap <strong>Export my data</strong> in the same <strong>Your data</strong> section.</p>

<h2>Option 2: request deletion by email</h2>
<p>If you can’t use the app, or you have already uninstalled it, email
<a href="mailto:{PRIVACY_EMAIL}?subject=Delete%20my%20MAJA%20account">{PRIVACY_EMAIL}</a>
with the subject “Delete my MAJA account”. Send it from the email address you use to sign in, and
include your player ID if you know it. You do not need to reinstall the app. We may ask you to
confirm the request, and we will complete it within 30 days.</p>

<h2>What gets deleted</h2>
<ul>
  <li>Your MAJA account and your sign-in record (email address) with our authentication provider.</li>
  <li>Your display name, bio, avatar and date of birth.</li>
  <li>Your answers to polls and quizzes, mini-game plays, scores, streaks and daily stats.</li>
  <li>Your comments, likes, shares and share card images.</li>
  <li>Your friend connections and requests.</li>
  <li>Your interests, notification preferences and push tokens.</li>
  <li>Any data export files we created for you.</li>
</ul>

<h2>What may be kept</h2>
<p>Gameplay analytics and reports you made about other content may be kept in a form that no longer
identifies you. Limited records may be kept longer where needed for security, fraud prevention or
legal obligations. Backups are overwritten on their normal schedule. Your MAJA account is closed
once deletion is complete.</p>

<h2>Guest players</h2>
<p>If you only played as a guest, your activity is linked to a random token on your device, not to
your name or email. Uninstalling the app removes that token. If you want guest activity deleted
too, email <a href="mailto:{PRIVACY_EMAIL}?subject=Delete%20my%20MAJA%20guest%20data">{PRIVACY_EMAIL}</a>
and we’ll help.</p>

<h2>Facebook and Meta</h2>
<p>MAJA does not use Facebook Login and does not receive your Facebook profile. The app uses the
Meta SDK only to measure ads; you can limit that as described in our
<a href="/privacy">Privacy Policy</a>, and manage data Meta holds about you in your Facebook
settings.</p>
"""

_PRIVACY_BODY = f"""
<p>MAJA is a feed of quick polls, trivia and mini-games you can play alone or with friends. This
policy explains what information the MAJA mobile app and its services collect, why, who it is
shared with, and the choices you have. MAJA is operated by MAJA (“we”, “us”).</p>

<h2>Information we collect</h2>
<ul>
  <li><strong>Account details.</strong> If you create an account we receive your email address, or,
  if you sign in with Google, your Google account ID, name and email address. Passwords are handled
  by our authentication provider (Supabase) and are never visible to us. When you link a guest
  session to an account we may ask for your date of birth to confirm you meet the minimum age.</li>
  <li><strong>Profile.</strong> Your display name, bio, avatar, player ID and your default
  visibility setting (public, friends or private).</li>
  <li><strong>Activity in the app.</strong> Your answers to polls and quizzes, mini-games you play
  and your scores, streaks and daily stats, the topics you choose as interests, likes, comments,
  shares and share cards, friend requests and friendships, and reports you submit about content or
  other players.</li>
  <li><strong>Guest play.</strong> You can play without an account. We then create a random guest
  session token stored on your device; your activity is linked to that session, not to your name or
  email. If you later sign in, that activity moves to your account.</li>
  <li><strong>Gameplay analytics.</strong> Events such as a game starting, a round finishing,
  scores, timings and the app version, linked to your account or guest session. We use these to
  balance difficulty and improve games.</li>
  <li><strong>Device and technical data.</strong> Your IP address is used briefly to protect the
  service against abuse (for example rate limiting). Preferences such as language, sound settings
  and cached content are stored on your device. If you turn on push notifications we store a device
  push token and your notification preferences.</li>
  <li><strong>Advertising measurement (Meta SDK).</strong> The app includes the Meta (Facebook)
  SDK, which records app installs, app launches and app events, along with device information and
  your device advertising identifier, so we can measure which ads brought people to MAJA. On iOS
  the advertising identifier is only shared if you allow tracking in the App Tracking Transparency
  prompt.</li>
</ul>
<p>We do not collect your contacts, precise location, microphone or camera. The app only reads your
clipboard when you tap the button to paste a friend’s player ID.</p>

<h2>How we use information</h2>
<ul>
  <li>To run MAJA: show your feed, record answers and scores, show crowd results, streaks and leaderboards.</li>
  <li>To power social features you choose to use, such as friends, comments, likes and sharing.</li>
  <li>To personalise content using the interests and language you pick.</li>
  <li>To keep MAJA safe: prevent abuse and spam, review reports and enforce our rules.</li>
  <li>To understand and improve the app, including game difficulty and performance.</li>
  <li>To measure the performance of our advertising campaigns.</li>
  <li>To send notifications you have opted in to.</li>
</ul>

<h2>What other people can see</h2>
<p>Other players can see your display name, avatar, bio and player ID, comments you post, and,
depending on your visibility setting, your answers and activity. You can change your default
visibility at any time in the app under <strong>Vault → Privacy</strong>.</p>

<h2>Who we share information with</h2>
<p>We do not sell your personal information. We share it only with:</p>
<ul>
  <li><strong>Service providers</strong> that host and run MAJA for us: Supabase (authentication,
  database and file storage), Railway (API servers) and Vercel (website hosting).</li>
  <li><strong>Google</strong>, when you choose to sign in with Google.</li>
  <li><strong>Meta Platforms</strong>, through the Meta SDK described above, for ad measurement.
  Meta’s use of this data is governed by the
  <a href="https://www.facebook.com/privacy/policy/">Meta Privacy Policy</a>.</li>
  <li><strong>Apps you share to.</strong> When you share a result or invite, the content goes to
  the app you pick in your device’s share sheet.</li>
  <li><strong>Legal and safety.</strong> When required by law, or to protect the rights, safety and
  property of our users, the public or us.</li>
</ul>

<h2>Advertising choices</h2>
<ul>
  <li><strong>iOS:</strong> choose “Ask App Not to Track” when prompted, or turn off tracking for
  MAJA in Settings → Privacy &amp; Security → Tracking.</li>
  <li><strong>Android:</strong> delete or reset your advertising ID in Settings → Privacy → Ads
  (the exact path varies by device).</li>
  <li>You can also manage how Meta uses data for ads in your
  <a href="https://www.facebook.com/adpreferences/">Facebook ad preferences</a>.</li>
</ul>

<h2>How long we keep information</h2>
<p>We keep your information while your account is active. When you delete your account, we remove
your profile details and activity as described on our
<a href="/data-deletion">account deletion page</a>, generally within 30 days. Limited records may
be kept longer where needed for security, fraud prevention or legal obligations, and backups are
overwritten on their normal schedule. Guest activity that is never linked to an account is not tied
to your identity.</p>

<h2>Your choices and rights</h2>
<ul>
  <li>Edit your display name, bio and visibility in the app at any time.</li>
  <li>Request a copy of your data in the app under <strong>Vault → Your data → Export my data</strong>.</li>
  <li>Delete your account in the app under <strong>Vault → Your data → Delete account</strong>, or
  by email (see <a href="/data-deletion">how to delete your account</a>).</li>
  <li>Turn notifications on or off in the app or in your device settings.</li>
</ul>
<p>Depending on where you live, you may have further rights to access, correct, delete or object to
the use of your information. To exercise them, contact us at
<a href="mailto:{PRIVACY_EMAIL}">{PRIVACY_EMAIL}</a>.</p>

<h2>Children</h2>
<p>MAJA is not intended for children under 13, and we do not knowingly collect personal information
from them. If you believe a child under 13 has given us information, contact us at
<a href="mailto:{PRIVACY_EMAIL}">{PRIVACY_EMAIL}</a> and we will delete it.</p>

<h2>Security and storage</h2>
<p>We use encryption in transit, access controls and other safeguards to protect your information.
No method of storage or transmission is completely secure. Our providers may store and process
information in countries other than yours.</p>

<h2>Changes to this policy</h2>
<p>We may update this policy from time to time. We will change the “Last updated” date above and,
for significant changes, let you know in the app.</p>

<h2>Contact us</h2>
<p>Questions or requests about your privacy:
<a href="mailto:{PRIVACY_EMAIL}">{PRIVACY_EMAIL}</a>.</p>
"""


@router.get("/data-deletion", response_class=HTMLResponse, include_in_schema=False)
async def data_deletion_page() -> HTMLResponse:
    return HTMLResponse(_page("Delete your account · MAJA", "Delete your MAJA account", _DELETION_BODY))


@router.get("/delete-account", include_in_schema=False)
async def delete_account_redirect() -> RedirectResponse:
    return RedirectResponse("/data-deletion", status_code=308)


@router.get("/privacy", response_class=HTMLResponse, include_in_schema=False)
async def privacy_page() -> HTMLResponse:
    return HTMLResponse(_page("Privacy Policy · MAJA", "Privacy Policy", _PRIVACY_BODY))
