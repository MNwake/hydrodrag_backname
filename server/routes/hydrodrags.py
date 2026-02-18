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