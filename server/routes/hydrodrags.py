from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse


from core.models.hydrodrags import HydroDragsConfig
from server.base_models.hydrodrags import HydroDragsConfigBase


router = APIRouter(prefix="/hydrodrags", tags=["Health"])


@router.get("/config", response_model=HydroDragsConfigBase)
async def get_hydrodrags_config():
    cfg = HydroDragsConfig.get()
    return HydroDragsConfigBase.from_mongo(cfg)


@router.get("/privacy", response_class=HTMLResponse, include_in_schema=False)
async def privacy_policy():
    return HTMLResponse(
        """
<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width,initial-scale=1" />
  <meta name="robots" content="noindex" />
  <title>Hydrodrags – Privacy Policy</title>
  <style>
    body { font-family: -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Arial,sans-serif; margin: 0; padding: 0; color:#111; }
    .wrap { max-width: 900px; margin: 0 auto; padding: 28px 18px 60px; }
    h1 { margin: 0 0 6px; font-size: 28px; }
    .muted { color:#555; margin: 0 0 18px; }
    h2 { margin-top: 22px; font-size: 18px; }
    p, li { line-height: 1.5; }
    code { background: #f3f3f3; padding: 2px 6px; border-radius: 6px; }
    .card { background:#fafafa; border:1px solid #eee; border-radius:12px; padding:14px 14px; }
  </style>
</head>
<body>
  <div class="wrap">
    <h1>Hydrodrags Privacy Policy</h1>
    <p class="muted">Effective date: February 18, 2026</p>

    <div class="card">
      <p><strong>Summary:</strong> Hydrodrags collects basic account and event-registration information to operate the app (e.g., racer profiles, event registration, results). We do not sell your personal information.</p>
    </div>

    <h2>Information We Collect</h2>
    <p>When you create an account or register for events, we may collect:</p>
    <ul>
      <li>Contact information (name, email address, phone number)</li>
      <li>Profile information (date of birth, address if provided)</li>
      <li>Event participation details (registrations, class entries, results)</li>
      <li>Technical information needed to operate the service (e.g., basic logs for security and troubleshooting)</li>
    </ul>

    <h2>How We Use Information</h2>
    <ul>
      <li>To create and manage user accounts</li>
      <li>To process event registrations and display results</li>
      <li>To communicate important updates (e.g., registration confirmations, event notices)</li>
      <li>To maintain security, prevent fraud, and troubleshoot issues</li>
    </ul>

    <h2>Payments</h2>
    <p>If you pay entry fees through the app, payments may be processed by a third-party payment provider (e.g., PayPal). Payment providers may collect information necessary to process transactions. We do not store full payment card details on our servers.</p>

    <h2>Sharing of Information</h2>
    <p>We may share information only as needed to provide the service, such as:</p>
    <ul>
      <li>With event organizers/admins to manage registrations and results</li>
      <li>With service providers that help operate the app (hosting, email, payments)</li>
      <li>If required by law or to protect rights, safety, and security</li>
    </ul>

    <h2>Data Retention</h2>
    <p>We retain personal information only as long as necessary to provide the service, comply with legal obligations, resolve disputes, and enforce agreements.</p>

    <h2>Your Choices</h2>
    <ul>
      <li>You may request access, correction, or deletion of your account data by contacting us.</li>
      <li>You may opt out of non-essential communications where applicable.</li>
    </ul>

    <h2>Security</h2>
    <p>We use reasonable administrative, technical, and physical safeguards designed to protect your information. No method of transmission or storage is 100% secure.</p>

    <h2>Children’s Privacy</h2>
    <p>Hydrodrags is not intended for children under 13. If we learn we have collected personal information from a child under 13, we will delete it.</p>

    <h2>Changes to This Policy</h2>
    <p>We may update this policy from time to time. We will revise the effective date above when changes are made.</p>

    <h2>Contact</h2>
    <p>For privacy questions or requests, contact:</p>
    <p>
      <strong>Hydrodrags Support</strong><br/>
      Email: <a href="mailto:theo@hkoesterventures.com">theo@koesterventures.com</a>
    </p>

    <p class="muted">If you need this policy customized for specific features (photos, location, analytics SDKs), update this page accordingly.</p>
  </div>
</body>
</html>
        """.strip()
    )


@router.get("/delete-account", response_class=HTMLResponse, include_in_schema=False)
async def delete_account_page():
    return HTMLResponse(
        """
<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width,initial-scale=1" />
  <title>HydroDrags – Delete Account</title>
  <style>
    body { font-family: -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Arial,sans-serif; margin: 0; padding: 0; color:#111; }
    .wrap { max-width: 600px; margin: 0 auto; padding: 40px 20px; }
    h1 { margin-bottom: 10px; }
    .card { background:#fafafa; border:1px solid #eee; border-radius:12px; padding:20px; margin-top:20px; }
    input { width:100%; padding:10px; margin-top:10px; margin-bottom:10px; border-radius:8px; border:1px solid #ccc; }
    button { padding:10px 16px; border:none; border-radius:8px; background:#111; color:#fff; cursor:pointer; }
    button:hover { opacity:.9; }
    .muted { color:#555; font-size:14px; }
    .message { margin-top:15px; font-weight:500; }
  </style>
</head>
<body>
  <div class="wrap">
    <h1>Delete HydroDrags Account</h1>
    <p class="muted">
      You may permanently delete your HydroDrags account and associated personal data at any time.
    </p>

    <div class="card">
      <div id="step1">
        <label>Email associated with your account:</label>
        <input type="email" id="email" required />
        <button onclick="requestCode()">Send Verification Code</button>
      </div>

      <div id="step2" style="display:none;">
        <label>Enter verification code:</label>
        <input type="text" id="code" />
        <button onclick="deleteAccount()">Delete My Account</button>
      </div>

      <div class="message" id="message"></div>
    </div>

    <div class="card">
      <h3>What Happens When You Delete Your Account</h3>
      <ul>
        <li>Your profile information (name, email, phone, date of birth)</li>
        <li>Your event registrations and uploaded files</li>
        <li>Your stored authentication tokens</li>
      </ul>
      <p>
        Account data is permanently deleted within 30 days of confirmation.
        Certain anonymized competition statistics may be retained.
      </p>
    </div>
  </div>

  <script>
    const API_BASE = "/auth";

    async function requestCode() {
      const email = document.getElementById("email").value;

      const res = await fetch(`${API_BASE}/request-code`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ email })
      });

      if (res.ok) {
        document.getElementById("step2").style.display = "block";
        document.getElementById("message").innerText =
          "Verification code sent to your email.";
      } else {
        document.getElementById("message").innerText =
          "Error sending verification code.";
      }
    }

    async function deleteAccount() {
      const email = document.getElementById("email").value;
      const code = document.getElementById("code").value;

      const res = await fetch(`${API_BASE}/delete-account`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ email, code })
      });

      if (res.ok) {
        document.getElementById("message").innerText =
          "Your account has been permanently deleted.";
      } else {
        document.getElementById("message").innerText =
          "Invalid or expired code.";
      }
    }
  </script>
</body>
</html>
        """.strip()
    )