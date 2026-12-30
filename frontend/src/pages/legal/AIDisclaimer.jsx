import React from "react";
import LegalLayout from "./LegalLayout";

export default function AIDisclaimer() {
  return (
    <LegalLayout
      title="AI Use & Liability Disclaimer"
      kicker="// Soliloquy · Legal · AI Disclaimer"
      effective="February 21, 2026"
    >
      <h2>1. The headline</h2>
      <p>
        Soliloquy is built on third-party large language models and synthetic-voice engines. Every
        reply you hear or see is a <strong>statistical guess</strong>, not a verified fact, not a
        professional opinion, and not advice. The Service may produce content that is wrong,
        biased, offensive, hallucinated, or out of date.{" "}
        <strong>You are responsible for verifying anything you rely on.</strong>
      </p>
      <p>
        This page sets out the limits of what Soliloquy is, what it isn&rsquo;t, and where your
        responsibility starts.
      </p>

      <h2>2. What Soliloquy is</h2>
      <ul>
        <li>A real-time voice and text roleplay simulator.</li>
        <li>A creative tool for voice actors, dungeon masters, and trainers to practice verbal
            interactions with emotionally-responsive AI characters.</li>
        <li>A character workshop with persona authoring, memory, voice tuning, and shareable
            personas.</li>
      </ul>

      <h2>3. What Soliloquy is <em>not</em></h2>
      <ul>
        <li>A licensed therapist, doctor, lawyer, accountant, financial advisor, or any other
            regulated professional. Persona system prompts may roleplay these professions
            <strong> for entertainment</strong> only.</li>
        <li>A source of truth for medical, legal, financial, tax, mental-health, safety,
            security, or any other consequential decisions.</li>
        <li>An emergency service. If you are in crisis, call your local emergency number or a
            licensed hotline (e.g., 988 in the US for suicide and crisis support).</li>
        <li>A real person. Personas are software; relationships with them have no legal effect.</li>
      </ul>

      <h2>4. AI output is unreliable by design</h2>
      <p>
        Large language models predict the next plausible token. They <strong>do not know</strong>{" "}
        what is true. They will confidently invent facts, citations, statistics, quotes, and
        events. Synthetic voices will read those inventions in a friendly, persuasive tone. Treat
        all output as <strong>creative draft material</strong> until independently verified.
      </p>

      <h2>5. Your responsibility for how the output is used</h2>
      <p>
        By using the Service you accept that <strong>you alone</strong> decide what to do with
        the output. You are solely responsible for:
      </p>
      <ul>
        <li>Verifying any factual claim before relying on it in the real world.</li>
        <li>Complying with the laws of your jurisdiction when you publish, broadcast, share, or
            commercially use the output (including copyright, defamation, advertising, broadcast,
            voice-likeness, and consumer-protection rules).</li>
        <li>Disclosing to your own audience when content was AI-assisted, where the law (or your
            employer&rsquo;s rules) requires it.</li>
        <li>Not presenting AI output as professional advice (medical, legal, financial,
            mental-health) to others.</li>
        <li>Not using the Service to harass, defraud, deceive, harm, or impersonate any real
            person without their explicit consent.</li>
      </ul>

      <h2>6. No advice, no professional relationship</h2>
      <p>
        Nothing the Service produces &mdash; whether spoken, written, generated, or implied &mdash;
        creates a doctor-patient, attorney-client, fiduciary, broker-client, therapist-client, or
        any other professional relationship. The maker of Soliloquy is not your lawyer, doctor,
        therapist, accountant, or financial advisor.
      </p>

      <h2>7. Voice likeness &amp; impersonation</h2>
      <p>
        Soliloquy uses synthetic voices provided by upstream vendors. You may <strong>not</strong>{" "}
        configure a persona to mimic the voice of a specific real, identifiable person without
        that person&rsquo;s explicit, demonstrable consent. You may not use the Service to create
        deepfake audio of any real person. Violations may be reported by us to the appropriate
        platforms and authorities and will result in account termination.
      </p>

      <h2>8. Adult content (NSFW Mode)</h2>
      <ul>
        <li>Adult Mode is opt-in and requires you to affirmatively confirm you are{" "}
            <strong>18 or older</strong>.</li>
        <li>All depicted or described persons must be 18 or older. Zero tolerance for sexual
            content involving anyone presented as a minor.</li>
        <li>Adult output is intended for solo creative use. You are responsible for ensuring it
            is legal where you are and how you use it.</li>
        <li>Even with Adult Mode on, the upstream model providers may decline to generate certain
            content. We do not override their safety filters.</li>
      </ul>

      <h2>9. Mental-health, safety, and crisis</h2>
      <p>
        Soliloquy is <strong>not</strong> a substitute for a licensed mental-health professional.
        If you are experiencing a mental-health emergency, suicidal thoughts, abuse, or a safety
        crisis, please contact a licensed local resource:
      </p>
      <ul>
        <li>United States: dial or text <strong>988</strong> (Suicide &amp; Crisis Lifeline).</li>
        <li>United Kingdom: <strong>Samaritans 116 123</strong>.</li>
        <li>European Union: <strong>112</strong> for general emergencies; local crisis lines vary
            by country.</li>
        <li>Other countries: visit <a href="https://findahelpline.com" target="_blank" rel="noreferrer">findahelpline.com</a>.</li>
      </ul>

      <h2>10. Release of liability</h2>
      <p>
        By using Soliloquy you release the maker, sub-processors, and any contributors from
        liability for any harm arising from:
      </p>
      <ul>
        <li>Reliance on AI-generated output.</li>
        <li>Emotional reactions to AI-generated content (offensive, distressing, or unexpected).</li>
        <li>Decisions you make based on a persona&rsquo;s response.</li>
        <li>Third-party actions taken in response to content you publish or share that originated
            on Soliloquy.</li>
        <li>Outages, data loss, latency, or degraded voice quality.</li>
      </ul>
      <p>
        To the maximum extent permitted by law, this release operates in addition to the
        limitation-of-liability and indemnification clauses in our{" "}
        <a href="/legal/terms">Terms of Service</a>.
      </p>

      <h2>11. Reporting abuse</h2>
      <p>
        If you encounter content that violates these rules (CSAM, harassment, deepfake
        impersonation, doxxing), email{" "}
        <a href="mailto:support@trysoliloquy.com?subject=Abuse%20report">support@trysoliloquy.com</a>{" "}
        with the persona ID, screenshot or transcript, and date. We will investigate and respond
        within 72 hours.
      </p>

      <h2>12. Contact</h2>
      <p>
        <a href="mailto:support@trysoliloquy.com">support@trysoliloquy.com</a> &middot; Discord{" "}
        <code>Azodan</code>
      </p>
    </LegalLayout>
  );
}
