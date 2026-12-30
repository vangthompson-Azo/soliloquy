import React from "react";
import LegalLayout from "./LegalLayout";

export default function CookiePolicy() {
  return (
    <LegalLayout
      title="Cookie Policy"
      kicker="// Soliloquy · Legal · Cookies"
      effective="February 21, 2026"
    >
      <h2>1. What this page covers</h2>
      <p>
        This page explains the cookies and similar browser-side storage that Soliloquy uses, what
        each one is for, and how you can disable them. We use the minimum set required for the
        Service to function &mdash; <strong>no third-party advertising cookies, no cross-site
        tracking pixels</strong>.
      </p>

      <h2>2. Cookies we set</h2>
      <h3>2.1 Strictly necessary</h3>
      <ul>
        <li>
          <code>pf_token</code> &mdash; an HTTP-only, secure session cookie containing your signed
          JWT. Set when you log in or register, cleared on logout. Without this you cannot stay
          signed in.
        </li>
      </ul>

      <h3>2.2 Local storage (not technically a cookie, similar in spirit)</h3>
      <ul>
        <li>
          <code>pf_user</code> &mdash; a cached copy of your basic user profile (id, email, display
          name, avatar URL) so the cockpit can render instantly on page reload. Cleared on logout.
        </li>
        <li>
          <code>sl_welcome_session_&lt;user_id&gt;</code> &mdash; remembers that you&rsquo;ve seen
          the Hannah welcome modal this browser session.
        </li>
        <li>
          <code>sl_spam_notice_pending_&lt;user_id&gt;</code> &mdash; flag that fires the
          one-time &ldquo;check your spam folder&rdquo; pop-up after registration. Cleared once
          dismissed.
        </li>
        <li>
          <code>sl_ref_code</code> &mdash; the referral code from a <code>?ref=</code> URL, held in
          session storage so it survives the click from the landing page to the sign-up form.
          Cleared once registration completes.
        </li>
      </ul>

      <h3>2.3 Strictly third-party (set by sub-processors only when you interact with them)</h3>
      <ul>
        <li><strong>Stripe</strong> may set its own cookies during checkout for fraud prevention
            and to remember your session. We do not control these cookies; see Stripe&rsquo;s{" "}
            <a href="https://stripe.com/cookies-policy/legal" target="_blank" rel="noreferrer">cookie policy</a>.</li>
        <li><strong>Cloudflare</strong> may set the <code>__cf_bm</code> bot-management cookie at
            the network edge to distinguish humans from automated traffic. See{" "}
            <a href="https://www.cloudflare.com/cookie-policy/" target="_blank" rel="noreferrer">Cloudflare&rsquo;s cookie policy</a>.</li>
      </ul>

      <h2>3. Analytics &amp; advertising</h2>
      <p>
        We do <strong>not</strong> use Google Analytics, Meta Pixel, advertising cookies, or any
        cross-site tracking technology. We do not embed third-party ad scripts.
      </p>

      <h2>4. How to disable cookies</h2>
      <p>
        You can clear cookies and local storage from your browser settings at any time. Disabling
        the <code>pf_token</code> session cookie will sign you out and prevent re-authentication.
      </p>

      <h2>5. Do Not Track</h2>
      <p>
        Most browsers send a &ldquo;Do Not Track&rdquo; signal. Because Soliloquy does not run
        cross-site tracking in the first place, our behavior is the same whether DNT is on or off.
      </p>

      <h2>6. Changes</h2>
      <p>
        We&rsquo;ll update the &ldquo;Effective&rdquo; date and post a notice in the cockpit when
        material changes are made.
      </p>

      <h2>7. Contact</h2>
      <p>
        <a href="mailto:support@trysoliloquy.com">support@trysoliloquy.com</a> &middot; Discord{" "}
        <code>Azodan</code>
      </p>
    </LegalLayout>
  );
}
