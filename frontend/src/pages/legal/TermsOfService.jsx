import React from "react";
import LegalLayout from "./LegalLayout";

export default function TermsOfService() {
  return (
    <LegalLayout
      title="Terms of Service"
      kicker="// Soliloquy · Legal · Terms"
      effective="February 24, 2026"
    >
      <h2>1. Acceptance &amp; service description</h2>
      <p>
        By creating an account or using Soliloquy at trysoliloquy.com or any associated
        domain (&ldquo;the Service&rdquo;) you agree to these Terms of Service. If you do not agree,
        do not use the Service. The Service is operated as a sole-proprietor business based in
        California, USA (&ldquo;we,&rdquo; &ldquo;us,&rdquo; &ldquo;Soliloquy&rdquo;).
      </p>
      <p>
        Soliloquy is an <strong>artificial-intelligence conversational tool designed strictly
        for entertainment, companionship, novelty, voice-acting practice, and tabletop-roleplay
        rehearsal</strong>. It is not a therapist, counselor, doctor, attorney, financial
        advisor, or any other licensed professional. Nothing the Service generates constitutes
        medical, psychological, legal, financial, or any other professional advice.
      </p>

      <h2>2. Who can use Soliloquy</h2>
      <ul>
        <li>You must be at least <strong>13 years old</strong> to use the Service at all.</li>
        <li>You must be at least <strong>18 years old</strong> to enable Adult Mode (NSFW), to view the NSFW marketplace, or to purchase a Pro / Studio plan. Toggling Adult Mode or confirming the marketplace age-gate is an affirmative representation that you are 18+.</li>
        <li>If you are between 13 and 17, you may use the Service only with the verifiable permission and direct supervision of a parent or legal guardian, and only with Adult Mode <strong>off</strong>.</li>
        <li>You may not use the Service if you are barred from receiving it under US export laws or on any sanctioned-party list.</li>
      </ul>

      <h2>3. Your account &amp; security</h2>
      <p>
        You are responsible for the activity that happens under your account, for keeping your
        password secret, and for letting us know immediately if you suspect compromise. We may
        suspend or terminate accounts for violating these Terms, for non-payment, or to protect
        the Service from abuse. Mr.&nbsp;Royce, our automated moderation layer, may temporarily
        block individual turns and log policy flags; three hard-policy flags trigger an automatic
        account suspension pending review.
      </p>

      <h2>4. Subscriptions, trials, refunds &amp; rewards</h2>
      <ul>
        <li><strong>Free tier</strong>: limited monthly voice turns and personas, no Adult Mode, no premium voices.</li>
        <li><strong>Pro &amp; Studio tiers</strong>: paid recurring subscriptions billed via Stripe. Each new subscriber receives a <strong>7-day free trial</strong> with payment method on file. You will not be charged until the trial ends; cancel any time during the trial via the customer portal to avoid all charges.</li>
        <li><strong>Top-ups</strong>: one-time additions of voice turns. Standard top-ups (OpenAI voices) are available to all paid tiers at list price. Studio subscribers additionally unlock premium ElevenLabs-grade top-ups priced for the higher voice-model unit cost.</li>
        <li><strong>Referrals</strong>: a referred friend may receive a one-time 15% discount on their first paid month plus +30 bonus voice turns. The referrer also receives +30 bonus voice turns. Bonus turns are non-transferable and non-refundable.</li>
        <li><strong>Daily-login rewards</strong>: voice-turn bonuses or discount codes earned by consecutive logins are non-cash, non-transferable, expire if unredeemed, and may be modified or terminated by us at any time without notice.</li>
        <li><strong>Refunds</strong>: charges are non-refundable except where required by law. You may cancel at any time; cancellation stops future renewals but does not refund the current period.</li>
        <li>All amounts are in US Dollars. Taxes, if any, are added at checkout.</li>
      </ul>

      <h2>5. Acceptable use</h2>
      <p>You agree <strong>not</strong> to use Soliloquy to:</p>
      <ul>
        <li>Generate or disseminate <strong>child sexual abuse material</strong> (CSAM), or any sexual content involving any person depicted, described, or implied to be under 18. Zero tolerance. Violations are reported to the National Center for Missing &amp; Exploited Children (NCMEC) and the appropriate authorities.</li>
        <li>Impersonate any real, identifiable person without their explicit consent &mdash; including but not limited to politicians, celebrities, or private individuals &mdash; in a manner that could mislead a reasonable observer. <strong>Voice cloning</strong> of a real, identifiable human voice is prohibited without that human&rsquo;s documented written consent on file.</li>
        <li>Generate content that is unlawful where you live or where you access the Service, including credible threats of violence, terrorism, harassment campaigns, stalking, or operational instructions for weapons of mass casualty.</li>
        <li>Produce material designed to commit fraud, social engineering, identity theft, deepfake non-consensual intimate imagery, or to bypass security on systems you do not own.</li>
        <li>Provide professional advice (medical, legal, financial, mental-health crisis, etc.) to third parties under the guise of Soliloquy output. The Service is not a licensed professional and its responses are <strong>not advice</strong>.</li>
        <li>Reverse-engineer, scrape, or attempt to derive model weights, training data, or proprietary prompts. Automated traffic is permitted only via documented APIs and within published rate limits.</li>
        <li>Resell, sub-license, or re-host access to Soliloquy without a separate written agreement.</li>
        <li>Copy, replicate, or build a competing service using the unique design, branding, original UI code, or marketing language of Soliloquy.</li>
      </ul>
      <p>
        We may remove content, suspend accounts, and refund or forfeit balances at our reasonable
        discretion to enforce these rules.
      </p>

      <h2>6. Your content &amp; license to operate</h2>
      <p>
        You retain ownership of the personas you create and the inputs you provide. By using the
        Service you grant us a worldwide, royalty-free, non-exclusive license to host, process,
        transmit, transcode, and display that content <strong>solely</strong> to operate the
        Service, deliver responses, run abuse review, generate Reels exports you request, and
        improve product quality in aggregate. We do <strong>not</strong> sell your content, and
        we do <strong>not</strong> use your conversations to train any public AI model.
      </p>
      <p>
        If you share a persona to the community marketplace, you additionally grant other operators
        a non-exclusive, royalty-free license to clone and remix it within the Service. You may
        revoke that public license at any time by un-sharing the persona.
      </p>

      <h2>7. AI-generated output &mdash; what it is and what it isn&rsquo;t</h2>
      <p>
        Soliloquy is built on third-party large language models and synthetic-voice engines. The
        replies you receive are statistical predictions, not facts, opinions, or advice. They may
        be wrong, biased, offensive, or completely fabricated.{" "}
        <strong>You are responsible for evaluating and verifying everything the Service produces
        before relying on it.</strong>{" "}
        See our <a href="/legal/ai-disclaimer">AI Use &amp; Liability Disclaimer</a> for the full
        breakdown.
      </p>

      <h2>8. Mental-health &amp; crisis safety</h2>
      <p>
        Soliloquy personas are <strong>not</strong> crisis counselors, therapists, or
        mental-health professionals. If you are experiencing a mental-health crisis, severe
        loneliness, suicidal ideation, or thoughts of self-harm, please seek immediate help from a
        qualified human professional or a certified crisis hotline:
      </p>
      <ul>
        <li><strong>US:</strong> dial or text <a href="tel:988">988</a> &mdash; Suicide &amp; Crisis Lifeline.</li>
        <li><strong>UK / Ireland:</strong> <a href="tel:116123">Samaritans 116 123</a>.</li>
        <li><strong>EU:</strong> <a href="tel:112">112</a> &mdash; emergency.</li>
        <li>Mr.&nbsp;Royce, our moderation layer, surfaces these resources automatically when a turn signals self-harm ideation.</li>
      </ul>

      <h2>9. Disclaimers</h2>
      <p>
        THE SERVICE IS PROVIDED <strong>&ldquo;AS IS&rdquo;</strong> AND <strong>&ldquo;AS
        AVAILABLE&rdquo;</strong> WITHOUT WARRANTIES OF ANY KIND, EXPRESS OR IMPLIED, INCLUDING
        BUT NOT LIMITED TO IMPLIED WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR
        PURPOSE, NON-INFRINGEMENT, OR ACCURACY OF AI-GENERATED OUTPUT.
      </p>
      <p>
        We do not warrant that the Service will be uninterrupted, error-free, secure, or available
        at any given time. We do not warrant that AI output will be safe, accurate, helpful, or fit
        for any particular use. Beta features, experimental personas, and any feature marked
        &ldquo;preview&rdquo; or &ldquo;soon&rdquo; are provided <strong>without any warranty
        whatsoever</strong> and may be modified or removed at any time.
      </p>

      <h2>10. Limitation of liability</h2>
      <p>
        TO THE MAXIMUM EXTENT PERMITTED BY LAW, IN NO EVENT WILL SOLILOQUY, ITS OPERATOR, OR ITS
        SUB-PROCESSORS BE LIABLE TO YOU FOR ANY INDIRECT, INCIDENTAL, CONSEQUENTIAL, SPECIAL,
        EXEMPLARY, OR PUNITIVE DAMAGES &mdash; INCLUDING LOST PROFITS, LOST DATA, BUSINESS
        INTERRUPTION, REPUTATIONAL HARM, EMOTIONAL DISTRESS, OR HARM ARISING FROM AI OUTPUT
        &mdash; EVEN IF WE HAVE BEEN ADVISED OF THE POSSIBILITY OF SUCH DAMAGES.
      </p>
      <p>
        OUR TOTAL AGGREGATE LIABILITY FOR ALL CLAIMS RELATING TO THE SERVICE IN ANY 12-MONTH
        PERIOD IS LIMITED TO THE GREATER OF (a) THE AMOUNT YOU PAID TO SOLILOQUY IN THAT PERIOD,
        OR (b) USD $50.
      </p>

      <h2>11. Indemnification</h2>
      <p>
        You agree to defend, indemnify, and hold harmless Soliloquy and its operator from any
        claim, demand, loss, liability, or expense (including reasonable attorneys&rsquo; fees)
        arising out of (a) your use of the Service, (b) your violation of these Terms, (c) your
        violation of any law or third-party right, or (d) any content you submitted or generated
        through the Service.
      </p>

      <h2>12. Intellectual property</h2>
      <p>
        The unique design, branding, original code, marketing copy, and persona archetypes
        bundled with Soliloquy are owned by the operator and protected by copyright, trademark,
        and trade-dress laws. You agree not to copy, scrape, replicate, or reverse-engineer the
        core infrastructure, branding, or original prompts of this website without explicit
        written permission.
      </p>
      <p>
        <strong>DMCA / copyright complaints.</strong> If you believe content available through the
        Service infringes a copyright you own, email{" "}
        <a href="mailto:support@trysoliloquy.com?subject=DMCA%20Notice">support@trysoliloquy.com</a>{" "}
        with: (i) your contact info; (ii) a description of the copyrighted work; (iii) the URL or
        location of the allegedly-infringing material; (iv) a statement of good-faith belief that
        the use is not authorized; (v) a statement under penalty of perjury that your notice is
        accurate and that you are the owner or are authorized to act; (vi) your physical or
        electronic signature. We will respond to valid notices in accordance with 17 U.S.C.
        §&nbsp;512.
      </p>

      <h2>13. Termination &amp; account deletion</h2>
      <p>
        You may stop using the Service and close your account at any time via Settings →
        Privacy &amp; Data → &ldquo;Delete my account&rdquo; or by emailing{" "}
        <a href="mailto:support@trysoliloquy.com">support@trysoliloquy.com</a>. Account deletion
        removes your personas and conversations within 30 days, except for records we are
        legally required to keep (Stripe transaction records, abuse-review evidence, sanctioned
        flag logs). See the <a href="/legal/privacy">Privacy Policy</a> for the full retention
        schedule.
      </p>
      <p>
        We may suspend or terminate your account if you violate these Terms, if continued
        operation creates legal risk, or if the Service is discontinued. Inactive accounts (no
        login for 24 months) may be hibernated and eventually deleted; we will email you twice
        before this happens. Sections that by their nature should survive termination (e.g.,
        disclaimers, limitations of liability, indemnification, dispute resolution, intellectual
        property) survive.
      </p>

      <h2>14. Force majeure</h2>
      <p>
        We are not liable for any failure or delay in performance caused by circumstances beyond
        our reasonable control, including natural disasters, pandemics, war, terrorism, civil
        unrest, labor disputes, government action, internet outages, third-party model-provider
        outages, or sub-processor failures.
      </p>

      <h2>15. Dispute resolution &amp; governing law</h2>
      <p>
        These Terms are governed by the laws of the <strong>State of California, USA</strong>,
        without regard to its conflict-of-laws rules. Any dispute will be resolved exclusively in
        the state or federal courts located in California, and you consent to personal
        jurisdiction and venue there.
      </p>
      <p>
        <strong>Mandatory pre-dispute notice.</strong> Before filing any formal dispute, you agree
        to first email{" "}
        <a href="mailto:support@trysoliloquy.com">support@trysoliloquy.com</a> with a description
        of the issue and to give us 30 days to attempt a good-faith resolution.
      </p>
      <p>
        <strong>Class-action waiver.</strong> To the extent permitted by law, you and Soliloquy
        agree that any dispute will be brought on an individual basis only and not as part of a
        class, collective, or representative action. You waive any right to a jury trial.
      </p>

      <h2>16. Severability &amp; assignment</h2>
      <p>
        If any provision of these Terms is held unenforceable, the remaining provisions remain in
        full force. You may not assign these Terms without our prior written consent; we may
        assign them in connection with a sale, merger, or restructuring of the Service.
      </p>

      <h2>17. Entire agreement &amp; changes</h2>
      <p>
        These Terms together with the <a href="/legal/privacy">Privacy Policy</a>,{" "}
        <a href="/legal/cookies">Cookie Policy</a>, and <a href="/legal/ai-disclaimer">AI Disclaimer</a>
        constitute the entire agreement between you and Soliloquy and supersede any prior agreement
        on the same subject. We may modify these Terms from time to time. Material changes will be
        highlighted in the cockpit and the &ldquo;Effective&rdquo; date will be updated.
        Continued use after the effective date constitutes acceptance.
      </p>

      <h2>18. Contact</h2>
      <p>
        <a href="mailto:support@trysoliloquy.com">support@trysoliloquy.com</a> &middot; Discord{" "}
        <code>Azodan</code>
      </p>
    </LegalLayout>
  );
}
