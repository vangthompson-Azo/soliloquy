import React from "react";
import LegalLayout from "./LegalLayout";

export default function PrivacyPolicy() {
  return (
    <LegalLayout
      title="Privacy Policy"
      kicker="// Soliloquy · Legal · Privacy"
      effective="February 21, 2026"
    >
      <h2>1. The short version</h2>
      <p>
        Soliloquy is a voice-to-voice AI roleplay tool. To make it work we collect the bare minimum:
        an account email, what you type or say to a persona, the persona&rsquo;s reply, and standard
        billing metadata when you subscribe. We do not sell your data, we do not run ad networks,
        and we do not train public AI models on your conversations.
      </p>

      <h2>2. Who runs Soliloquy</h2>
      <p>
        Soliloquy is operated as a sole-proprietor service by an independent maker (&ldquo;we,&rdquo;
        &ldquo;us,&rdquo; or &ldquo;Soliloquy&rdquo;), based in California, USA. You can reach the
        maker at <a href="mailto:support@trysoliloquy.com">support@trysoliloquy.com</a> or on
        Discord as <code>Azodan</code>.
      </p>

      <h2>3. What we collect</h2>
      <h3>3.1 Account data</h3>
      <ul>
        <li>Email address (used to sign in and to send transactional emails).</li>
        <li>A display name you choose.</li>
        <li>A securely-hashed password (we never see the plain text).</li>
        <li>Optional avatar image you upload or generate.</li>
        <li>Referral code (auto-generated) and, if you joined via a friend&rsquo;s link, the
            referrer&rsquo;s user ID.</li>
      </ul>

      <h3>3.2 Conversation data</h3>
      <ul>
        <li>The text or audio you submit while talking to a persona, and the persona&rsquo;s
            response (text + synthesized audio).</li>
        <li>Persona definitions you create (name, system prompt, voice settings, memory notes).</li>
        <li>Session-level metadata: timestamps, duration, scene/context settings, and the language
            you chose.</li>
      </ul>
      <p>
        Voice input is transcribed to text inside the request. Audio output is generated on-demand
        and not retained beyond what is needed to deliver the response and stream it back to your
        browser.
      </p>

      <h3>3.3 Billing data</h3>
      <p>
        Subscriptions and one-time purchases are processed by <strong>Stripe</strong>. We do
        <strong> not store</strong> your full card number, CVC, or bank credentials. We do store
        your Stripe customer ID, subscription tier, status, trial state, and the amount/date of
        completed charges.
      </p>

      <h3>3.4 Technical logs</h3>
      <ul>
        <li>IP address (used for rate-limiting login brute-force and for security auditing only).</li>
        <li>Browser user-agent and basic request metadata.</li>
        <li>Server logs of errors, latency, and quota usage.</li>
      </ul>
      <p>These logs are retained for up to 90 days, then automatically rotated out.</p>

      <h2>4. Cookies & local storage</h2>
      <p>
        Soliloquy uses cookies and your browser&rsquo;s local storage strictly for the service to
        function. See our <a href="/legal/cookies">Cookie Policy</a> for the full list. We do
        <strong> not use</strong> third-party advertising or analytics cookies.
      </p>

      <h2>5. How we use your data</h2>
      <ul>
        <li>To run the service: deliver replies, save your personas, gate your quotas.</li>
        <li>To send transactional emails: welcome, email verification, password reset, weekly
            digest (if you opted in), referral notifications, and billing receipts.</li>
        <li>To prevent abuse and brute-force attacks (per-IP / per-email rate limiting).</li>
        <li>To improve the product: read aggregate, de-identified usage metrics. We do not read
            individual conversations except when you explicitly send us one via a bug report.</li>
      </ul>

      <h2>6. Sub-processors we share data with</h2>
      <p>To deliver the service we send the minimum-necessary data to:</p>
      <ul>
        <li><strong>Stripe</strong> (payments) &mdash; email, name, billing address you supply, subscription state.</li>
        <li><strong>Resend</strong> (transactional email) &mdash; your email address and the email body.</li>
        <li><strong>OpenAI</strong> / <strong>Anthropic</strong> / <strong>Google</strong> (model providers, via the Emergent universal key) &mdash; the conversation text needed to generate a reply. Per the model providers&rsquo; enterprise terms, these inputs are <strong>not used to train their public models</strong>.</li>
        <li><strong>ElevenLabs</strong> (premium voice synthesis on Studio plans) &mdash; the text to be spoken and the voice ID. No persistent recording is kept by ElevenLabs.</li>
        <li><strong>Discord</strong> (optional, only if you link a Discord account) &mdash; the link token and your Discord user ID.</li>
        <li><strong>MongoDB Atlas</strong> &mdash; encrypted-at-rest primary database.</li>
        <li><strong>Cloudflare</strong> &mdash; CDN and basic DDoS protection.</li>
      </ul>
      <p>
        We do <strong>not</strong> sell, rent, or barter your data with anyone. We have no
        advertising partners.
      </p>

      <h2>7. Children</h2>
      <p>
        Soliloquy is not intended for users under 13. If you are between 13 and 17, you may use
        the service only with verifiable consent of a parent or legal guardian, and only with the
        Adult-Mode (NSFW) toggle <strong>off</strong>. Adult Mode requires the operator to
        affirmatively confirm they are 18 or older.
      </p>

      <h2>8. Your rights — CCPA, CPRA, GDPR, UK&nbsp;GDPR, LGPD</h2>
      <p>
        Depending on where you live, you have rights over the personal data we hold about you.
        These rights are exercisable free of charge and we will not discriminate against you for
        using them.
      </p>

      <h3>8.1 Your rights, no matter where you live</h3>
      <ul>
        <li><strong>Access</strong> &mdash; get a copy of the personal data we hold about you.</li>
        <li><strong>Correction / rectification</strong> &mdash; ask us to fix data that&rsquo;s wrong or stale.</li>
        <li><strong>Deletion / erasure</strong> &mdash; ask us to delete your account, personas, and conversations.</li>
        <li><strong>Portability</strong> &mdash; receive a machine-readable copy (JSON) of your data.</li>
        <li><strong>Opt out of optional processing</strong> &mdash; turn off product analytics, marketing emails, and 12-hour absence notifications via Settings → Privacy &amp; Data.</li>
        <li><strong>Non-discrimination</strong> &mdash; we will not deny service, charge different prices, or degrade quality because you exercised a right.</li>
      </ul>

      <h3>8.2 California residents (CCPA &amp; CPRA)</h3>
      <p>
        California gives you the rights above plus the right to know <em>what categories</em> of
        personal information we have collected, how we used it, and the categories of
        third&ndash;party recipients. Here&rsquo;s our current disclosure:
      </p>
      <ul>
        <li><strong>Categories we collect:</strong> identifiers (email, IP, user ID), commercial information (Stripe customer ID + subscription state), internet activity (request logs), user content (personas, conversations, voice transcripts).</li>
        <li><strong>Categories we do <u>not</u> collect:</strong> precise geolocation, biometric identifiers, genetic data, immigration status, union membership, financial-account credentials.</li>
        <li><strong>Sale or sharing for cross-context behavioral advertising:</strong> <strong>None.</strong> We have not sold or shared personal information in the last 12 months and have no plans to.</li>
        <li><strong>Sensitive personal information:</strong> we do not use it for purposes other than what the law allows (delivering the Service, security, abuse prevention).</li>
      </ul>
      <p>
        To exercise any California right, click <strong>&ldquo;Export my data&rdquo;</strong> or
        <strong> &ldquo;Delete my account&rdquo;</strong> on the in-app{" "}
        <a href="/app/account">Privacy &amp; Data</a> page, or email{" "}
        <a href="mailto:privacy@trysoliloquy.com">privacy@trysoliloquy.com</a>. You may also
        designate an authorized agent &mdash; we will verify their authority before acting.
      </p>

      <h3>8.3 European Economic Area, UK &amp; Switzerland (GDPR / UK&nbsp;GDPR)</h3>
      <p>
        If you are in the EEA, UK, or Switzerland, our legal bases for processing are:
      </p>
      <ul>
        <li><strong>Contract</strong> (Art.&nbsp;6(1)(b)) &mdash; to deliver the Service you signed up for.</li>
        <li><strong>Legitimate interest</strong> (Art.&nbsp;6(1)(f)) &mdash; to prevent abuse, secure the platform, and improve product quality in aggregate.</li>
        <li><strong>Consent</strong> (Art.&nbsp;6(1)(a)) &mdash; for optional marketing emails, the 12-hour absence notification feature, and the Adult-Mode toggle.</li>
        <li><strong>Legal obligation</strong> (Art.&nbsp;6(1)(c)) &mdash; tax retention, CSAM reporting under applicable law.</li>
      </ul>
      <p>
        Additional GDPR rights: right to object (Art.&nbsp;21), right to restrict processing
        (Art.&nbsp;18), right to lodge a complaint with your local supervisory authority. Soliloquy
        does <strong>not</strong> use automated decision-making with legal or similarly
        significant effect on you under Art.&nbsp;22.
      </p>
      <p>
        <strong>International transfers:</strong> data is processed in the United States. Where
        Standard Contractual Clauses are required, our sub-processors (Stripe, Resend,
        Cloudflare, MongoDB Atlas, etc.) operate under the European Commission&rsquo;s 2021 SCCs.
      </p>

      <h3>8.4 Brazil (LGPD), Canada (PIPEDA), other jurisdictions</h3>
      <p>
        The same access / correction / deletion / portability rights apply. Email{" "}
        <a href="mailto:privacy@trysoliloquy.com">privacy@trysoliloquy.com</a>; we will reply
        within 15 business days.
      </p>

      <h3>8.5 How to exercise your rights</h3>
      <ul>
        <li><strong>In-app, instantly:</strong> open <a href="/app/account">Settings → Privacy &amp; Data</a> and click <em>Export my data</em> or <em>Delete my account</em>.</li>
        <li><strong>By email:</strong> <a href="mailto:privacy@trysoliloquy.com">privacy@trysoliloquy.com</a>. Include the email tied to your account; we&rsquo;ll verify before acting.</li>
        <li><strong>Response time:</strong> 7 business days for access / export, 30 days for full deletion (some records are retained per law &mdash; see §&nbsp;8.6).</li>
      </ul>

      <h3>8.6 What we have to keep after deletion</h3>
      <p>
        Even after you delete your account, we are legally required to retain certain records:
      </p>
      <ul>
        <li><strong>Stripe transaction records</strong> &mdash; 7 years for tax / accounting under US IRC &sect;&nbsp;6001.</li>
        <li><strong>Abuse-review evidence</strong> &mdash; if your account was flagged for hard-policy violations (CSAM solicitation, threats, fraud), the flag record is retained for safety and law-enforcement cooperation.</li>
        <li><strong>Aggregate, de-identified usage metrics</strong> &mdash; not linkable to you.</li>
      </ul>
      <p>Everything else &mdash; personas, conversations, voice samples, profile, referral data &mdash; is wiped within 30 days.</p>

      <h2>9. Security</h2>
      <p>
        We use industry-standard practices: bcrypt password hashing, HTTPS everywhere, HTTP-only
        secure session cookies, server-side rate-limiting, and encrypted MongoDB Atlas. Soliloquy
        is run by a single maker; despite our best efforts we cannot guarantee absolute security.
        Please do not put real secrets, medical data, financial credentials, or other regulated
        data into persona conversations.
      </p>

      <h2>10. International transfers</h2>
      <p>
        Soliloquy operates from the United States. If you use the service from outside the US,
        your data will be transferred to and processed in the US, which may have different data
        protection rules than your home country.
      </p>

      <h2>11. Changes to this policy</h2>
      <p>
        We will update the &ldquo;Effective&rdquo; date above and post a notice in the cockpit
        when material changes are made. Continued use after the effective date constitutes
        acceptance of the updated policy.
      </p>

      <h2>12. Contact</h2>
      <p>
        For privacy questions, requests under CCPA/GDPR, or general curiosity, email{" "}
        <a href="mailto:support@trysoliloquy.com">support@trysoliloquy.com</a> or message{" "}
        <code>Azodan</code> on Discord.
      </p>
    </LegalLayout>
  );
}
