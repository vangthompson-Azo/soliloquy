import React, { useEffect, useState } from "react";
import { useAuth } from "../contexts/AuthContext";
import { useNavigate, useSearchParams } from "react-router-dom";
import api from "../lib/api";
import { toast } from "sonner";
import { ShieldWarning, Crown, Lightning, ArrowSquareOut, EnvelopeSimple, CheckCircle, Warning, Gift, Copy, Download, Trash, FileLock } from "@phosphor-icons/react";
import AvatarPicker from "../components/AvatarPicker";

const PACK_ORDER = [
  "pro_monthly", "studio_monthly",
  "topup_500", "topup_1500", "topup_5000",
  "topup_studio_500", "topup_studio_1500", "topup_studio_5000",
];

export default function Settings() {
  const { user, logout, refresh: refreshUser } = useAuth();
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const [billing, setBilling] = useState(null);
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [busy, setBusy] = useState(false);
  const [showNsfwModal, setShowNsfwModal] = useState(false);
  const [showMatureDisclaimerModal, setShowMatureDisclaimerModal] = useState(false);
  const [agreeMatureWarning, setAgreeMatureWarning] = useState(false);
  const [agreeMatureConsent, setAgreeMatureConsent] = useState(false);
  const [agreeMatureFiction, setAgreeMatureFiction] = useState(false);
  const [matureBusy, setMatureBusy] = useState(false);
  const [agreeAge, setAgreeAge] = useState(false);
  const [agreeTerms, setAgreeTerms] = useState(false);
  const [polling, setPolling] = useState(false);
  // Post-checkout state — when the polling effect detects "paid", we flip
  // this on so the "Send a gift" banner shows up above the page. Dismissible.
  const [justCheckedOut, setJustCheckedOut] = useState(false);
  const [showGiftBanner, setShowGiftBanner] = useState(true);
  // Email diagnostics
  const [emailBusy, setEmailBusy] = useState(false);
  const [emailResult, setEmailResult] = useState(null);
  // Referral state
  const [referral, setReferral] = useState(null);

  const loadReferral = async () => {
    try {
      const { data } = await api.get("/account/referral");
      setReferral(data);
    } catch { /* ignore */ }
  };

  const sendTestEmail = async () => {
    setEmailBusy(true);
    setEmailResult(null);
    try {
      const { data } = await api.post("/account/send-test-email");
      setEmailResult({ ok: true, ...data });
      toast.success("Welcome email queued — check your inbox.");
    } catch (e) {
      const status = e?.response?.status;
      const detail = e?.response?.data?.detail || "Send failed";
      setEmailResult({ ok: false, error: detail, status });
      if (status === 429) toast.error(detail);
      else toast.error(detail);
    } finally {
      setEmailBusy(false);
    }
  };

  const refresh = async () => {
    try {
      const { data } = await api.get("/billing/me");
      setBilling(data);
    } catch {
      /* ignore */
    }
  };

  useEffect(() => { refresh(); loadReferral(); loadPrivacyPrefs(); }, []);

  // Poll Stripe status if we came back with session_id
  useEffect(() => {
    const sid = params.get("session_id");
    if (!sid || polling) return;
    setPolling(true);
    let attempts = 0;
    const tick = async () => {
      attempts += 1;
      try {
        const { data } = await api.get(`/billing/checkout/status/${sid}`);
        if (data.payment_status === "paid") {
          toast.success("Payment complete — plan updated");
          await refresh();
          setPolling(false);
          setJustCheckedOut(true);
          navigate("/app/settings", { replace: true });
          return;
        }
        if (attempts < 8) setTimeout(tick, 2000);
        else { toast.info("Payment still processing — refresh in a minute."); setPolling(false); }
      } catch {
        if (attempts < 5) setTimeout(tick, 2000);
        else setPolling(false);
      }
    };
    tick();
  }, [params]);

  const startCheckout = async (pkg_id) => {
    setBusy(true);
    try {
      const { data } = await api.post("/billing/checkout", { package_id: pkg_id, origin_url: window.location.origin });
      window.location.href = data.url;
    } catch (e) {
      toast.error(e?.response?.data?.detail || "Checkout failed");
      setBusy(false);
    }
  };

  const changePassword = async (e) => {
    e.preventDefault();
    setBusy(true);
    try {
      await api.post("/auth/change-password", { current_password: current, new_password: next });
      toast.success("Password updated");
      setCurrent(""); setNext("");
    } catch (err) { toast.error(err?.response?.data?.detail || "Update failed"); }
    finally { setBusy(false); }
  };

  const consentNsfw = async () => {
    if (!agreeAge || !agreeTerms) { toast.error("Confirm 18+ and accept Terms"); return; }
    try {
      await api.post("/account/nsfw-consent", { over_18: true, accept_terms: true });
      toast.success("Adult mode enabled");
      setShowNsfwModal(false);
      refresh();
    } catch (e) { toast.error(e?.response?.data?.detail || "Could not enable"); }
  };

  const toggleNsfw = async () => {
    if (!billing) return;
    if (!billing.limits.can_nsfw) { toast.error("NSFW requires Pro or Studio. Upgrade below."); return; }
    if (!billing.nsfw_consent_at) { setShowNsfwModal(true); return; }
    try {
      const { data } = await api.post("/account/nsfw-toggle", { enabled: !billing.nsfw_enabled });
      toast.success(data.nsfw_enabled ? "Adult mode ON" : "Adult mode OFF");
      refresh();
    } catch (e) { toast.error(e?.response?.data?.detail || "Failed"); }
  };

  const openPortal = async () => {
    setBusy(true);
    try {
      const { data } = await api.post("/billing/portal", { origin_url: window.location.origin });
      window.location.href = data.url;
    } catch (e) {
      toast.error(e?.response?.data?.detail || "Could not open billing portal");
      setBusy(false);
    }
  };

  const [discordCode, setDiscordCode] = useState(null);
  // Privacy & Data section
  const [privacyPrefs, setPrivacyPrefs] = useState(null);
  const [deleteConfirm, setDeleteConfirm] = useState("");
  const [showDeleteModal, setShowDeleteModal] = useState(false);
  const [exporting, setExporting] = useState(false);

  const loadPrivacyPrefs = async () => {
    try {
      const { data } = await api.get("/account/privacy-prefs");
      setPrivacyPrefs(data.privacy_prefs);
    } catch { /* ignore */ }
  };

  const updatePrivacyPref = async (key, value) => {
    const prev = privacyPrefs;
    setPrivacyPrefs((p) => ({ ...(p || {}), [key]: value }));
    try {
      const { data } = await api.post("/account/privacy-prefs", { [key]: value });
      setPrivacyPrefs(data.privacy_prefs);
    } catch (e) {
      setPrivacyPrefs(prev);
      toast.error(e?.response?.data?.detail || "Could not save");
    }
  };

  const exportMyData = async () => {
    setExporting(true);
    try {
      const res = await api.get("/account/data-export", { responseType: "blob" });
      const blob = new Blob([res.data], { type: "application/json" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `soliloquy-data-export-${(user?.id || "me")}.json`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
      toast.success("Your data archive is downloading");
    } catch (e) {
      toast.error(e?.response?.data?.detail || "Export failed");
    } finally {
      setExporting(false);
    }
  };

  const submitDelete = async () => {
    if (deleteConfirm !== "DELETE") {
      toast.error('Type DELETE to confirm.');
      return;
    }
    try {
      const { data } = await api.post("/account/delete", { confirm: "DELETE" });
      toast.success("Account scheduled for deletion. Goodbye 👋");
      // Wait a tick so toast lands, then bounce to landing.
      setTimeout(async () => {
        try { await logout(); } catch { /* ignore */ }
        navigate("/");
      }, 1500);
      return data;
    } catch (e) {
      toast.error(e?.response?.data?.detail || "Could not schedule deletion");
    }
  };

  const generateDiscordCode = async () => {
    try {
      const { data } = await api.post("/account/discord/link-code");
      setDiscordCode(data);
      toast.success("Code generated — DM it to the bot within 10 minutes");
    } catch (e) {
      toast.error(e?.response?.data?.detail || "Failed");
    }
  };

  const unlinkDiscord = async () => {
    try {
      await api.delete("/account/discord/unlink");
      setDiscordCode(null);
      toast.success("Discord unlinked");
      refresh();
    } catch (e) {
      toast.error("Failed");
    }
  };

  const tier = billing?.tier || "free";
  const monthlyTurns = billing?.limits?.monthly_turns ?? 30;
  const turnsUsed = billing?.turns_used ?? 0;
  const topup = billing?.topup_turns ?? 0;

  return (
    <div className="p-6 md:p-10 max-w-4xl" data-testid="settings-page">
      <p className="overline mb-3">// Settings</p>
      <h1 className="font-display font-black tracking-tighter text-5xl mb-10">Cockpit settings</h1>

      {/* Post-checkout: nudge buyer to send a gift while their wallet is warm.
          Banner only appears the FIRST time after a successful checkout and
          can be dismissed independently from the auto-cleared session_id. */}
      {justCheckedOut && showGiftBanner && (
        <div
          className="mb-8 border border-[#FFCC0066] bg-gradient-to-r from-[#FFCC0014] to-transparent p-5 flex items-start gap-4"
          data-testid="post-checkout-gift-banner"
        >
          <Gift size={26} weight="fill" className="text-[#FFCC00] shrink-0 mt-0.5" />
          <div className="flex-1 min-w-0">
            <p className="overline text-[#FFCC00] mb-1">// One more thing</p>
            <p className="font-display tracking-tighter text-xl mb-1">Know someone who'd love this?</p>
            <p className="text-[#a0a0a0] text-sm">
              Wrap a month of Pro or a turn-pack for a friend. SOLO codes good for 5 years.
            </p>
          </div>
          <div className="flex items-center gap-2 shrink-0">
            <button
              type="button"
              data-testid="post-checkout-gift-cta"
              onClick={() => navigate("/app/gift")}
              className="overline px-4 py-2.5 bg-[#FFCC00] text-[#050505] border border-[#FFCC00] hover:bg-[#FFDA33] font-bold"
            >
              Send a gift &rarr;
            </button>
            <button
              type="button"
              data-testid="post-checkout-gift-dismiss"
              onClick={() => setShowGiftBanner(false)}
              aria-label="Dismiss"
              className="text-[#666] hover:text-white p-2"
            >
              ×
            </button>
          </div>
        </div>
      )}

      <div className="grid gap-1">
        <div className="cockpit-card p-6" data-testid="settings-avatar-card">
          <p className="overline text-[#555] mb-3">// Operator profile</p>
          <p className="text-[#a0a0a0] text-sm mb-4">{user?.display_name} · <span className="text-[#555]">{user?.email}</span></p>
          <AvatarPicker
            value={user?.avatar_url || ""}
            onChange={async (url) => {
              try {
                await api.put("/account/avatar", { avatar_url: url });
                await refreshUser?.();
                toast.success(url ? "Avatar updated" : "Avatar cleared");
              } catch (e) {
                toast.error(e?.response?.data?.detail || "Could not save avatar");
              }
            }}
            subject={`profile portrait of an operator named ${user?.display_name || "someone"}`}
          />
        </div>

        <div className="cockpit-card p-6" data-testid="settings-email-test-card">
          <p className="overline text-[#555] mb-3">// Email delivery</p>
          <div className="flex items-start gap-4 flex-wrap">
            <div className="flex-1 min-w-[260px]">
              <p className="font-display text-2xl tracking-tighter mb-1">Send test welcome email</p>
              <p className="text-[#a0a0a0] text-sm">
                Verify your Resend domain setup end-to-end. We&apos;ll resend the welcome email to <span className="text-[#f0f0f0]">{user?.email}</span>.
              </p>
              {emailResult?.ok && (
                <div className="mt-3 border border-[#00E5FF33] bg-[#00E5FF0d] px-3 py-2 text-xs text-[#a0a0a0] flex items-start gap-2" data-testid="email-test-result-success">
                  <CheckCircle size={14} className="text-[#00E5FF] mt-[2px] shrink-0" weight="fill" />
                  <div className="min-w-0">
                    <p className="text-[#f0f0f0]">Sent to <span className="text-[#00E5FF]">{emailResult.to}</span></p>
                    <p className="mt-1">From: <span className="text-[#f0f0f0]">{emailResult.from}</span></p>
                    {!emailResult.resend_configured && (
                      <p className="mt-1 text-[#FFCC00]">⚠ RESEND_API_KEY not set in this environment — no real email was dispatched. {emailResult.note}</p>
                    )}
                    {emailResult.resend_configured && (
                      <p className="mt-1 text-[#555]">Check your inbox in 10–30 seconds. Not seeing it? Look in spam, then verify your DNS records in Resend.</p>
                    )}
                  </div>
                </div>
              )}
              {emailResult?.ok === false && (
                <div className="mt-3 border border-[#FF3B3033] bg-[#FF3B300d] px-3 py-2 text-xs text-[#a0a0a0] flex items-start gap-2" data-testid="email-test-result-error">
                  <Warning size={14} className="text-[#FF3B30] mt-[2px] shrink-0" weight="fill" />
                  <p>{emailResult.error}</p>
                </div>
              )}
            </div>
            <button
              type="button"
              data-testid="send-test-email-btn"
              onClick={sendTestEmail}
              disabled={emailBusy}
              className="btn-primary inline-flex items-center gap-2 shrink-0"
            >
              <EnvelopeSimple size={14} weight="fill" />
              {emailBusy ? "Sending…" : "Send test email"}
            </button>
          </div>
          <div className="mt-4 pt-4 border-t border-[#1a1a1a]">
            <p className="overline text-[#555] mb-2">// Weekly digest</p>
            <p className="text-[#a0a0a0] text-xs mb-3">
              Curated weekly email: your scene count, top community personas, and a fresh scene prompt. Sent every Monday. Unsubscribe anytime.
            </p>
            <button
              type="button"
              data-testid="send-digest-now-btn"
              onClick={async () => {
                setEmailBusy(true); setEmailResult(null);
                try {
                  const { data } = await api.post("/account/digest/send-now");
                  setEmailResult({ ok: true, ...data, note: "Weekly digest delivered to Resend." });
                  toast.success("Digest sent — check your inbox.");
                } catch (e) {
                  setEmailResult({ ok: false, error: e?.response?.data?.detail || "Send failed" });
                  toast.error(e?.response?.data?.detail || "Send failed");
                } finally { setEmailBusy(false); }
              }}
              disabled={emailBusy}
              className="btn-secondary inline-flex items-center gap-2"
            >
              <EnvelopeSimple size={12} /> Send digest now
            </button>
          </div>
        </div>

        <div className="cockpit-card p-6" data-testid="settings-referral-card">
          <div className="flex items-start justify-between flex-wrap gap-3 mb-4">
            <div className="flex items-start gap-3">
              <Gift size={22} weight="duotone" className="text-[#FFCC00] mt-1 shrink-0" />
              <div>
                <p className="overline text-[#FFCC00] mb-1">// Refer a friend</p>
                <p className="font-display text-2xl tracking-tighter">Bring an operator. Earn turns.</p>
                <p className="text-[#a0a0a0] text-sm mt-1 max-w-xl">
                  Every friend who signs up with your link drops <strong className="text-white">+{referral?.bonus_turns_per_signup ?? 30}</strong> voice turns in both your accounts. Stackable, no cap.
                </p>
              </div>
            </div>
            <div className="text-right">
              <p className="overline text-[#555] mb-1">Signups</p>
              <p className="font-display text-3xl tracking-tight" data-testid="referral-count">{referral?.referrals_count ?? 0}</p>
              <p className="overline text-[#FFCC00]" data-testid="referral-earned">+{referral?.total_bonus_earned ?? 0} TURNS</p>
            </div>
          </div>
          <div className="border-t border-[#1a1a1a] pt-4 flex items-stretch gap-2 flex-wrap">
            <div className="flex-1 min-w-[240px] flex flex-col gap-1">
              <p className="overline text-[#555]">Your code</p>
              <code className="cockpit-input text-[#FFCC00] tracking-[0.3em] text-lg" data-testid="referral-code">
                {referral?.code || "…"}
              </code>
            </div>
            <div className="flex-1 min-w-[260px] flex flex-col gap-1">
              <p className="overline text-[#555]">Share link</p>
              <code className="cockpit-input text-[#00E5FF] text-xs break-all" data-testid="referral-share-url">
                {referral?.share_url || "…"}
              </code>
            </div>
            <div className="flex flex-col gap-1 justify-end">
              <button
                type="button"
                data-testid="referral-copy-link-btn"
                disabled={!referral?.share_url}
                onClick={() => {
                  if (!referral?.share_url) return;
                  navigator.clipboard.writeText(referral.share_url);
                  toast.success("Share link copied");
                }}
                className="btn-primary inline-flex items-center gap-2"
              >
                <Copy size={14} weight="bold" /> Copy link
              </button>
              <button
                type="button"
                data-testid="referral-copy-code-btn"
                disabled={!referral?.code}
                onClick={() => {
                  if (!referral?.code) return;
                  navigator.clipboard.writeText(referral.code);
                  toast.success("Code copied");
                }}
                className="btn-secondary inline-flex items-center gap-2"
              >
                <Copy size={12} /> Copy code
              </button>
            </div>
          </div>
        </div>

        {/* Gifting — Path A turn-gifts + Path C subscription-gifts. */}
        <div className="cockpit-card p-6 flex items-center justify-between flex-wrap gap-4" data-testid="settings-gift-card">
          <div className="flex items-start gap-3">
            <Gift size={22} weight="fill" className="text-[#FFCC00] mt-1 shrink-0" />
            <div>
              <p className="overline text-[#FFCC00] mb-1">// Send a gift</p>
              <p className="font-display text-2xl tracking-tighter">Gift turns or a month of Pro.</p>
              <p className="text-[#a0a0a0] text-sm mt-1 max-w-xl">
                Wrap a SOLO-XXXX-XXXX-XXXX code in a branded email. Recipient redeems at /redeem &mdash; valid 5 years.
              </p>
            </div>
          </div>
          <button
            type="button"
            data-testid="settings-open-gift-btn"
            onClick={() => navigate("/app/gift")}
            className="overline px-5 py-3 border border-[#FFCC00] text-[#FFCC00] hover:bg-[#FFCC0011]"
          >
            Open gift cockpit &rarr;
          </button>
        </div>

        {/* Redeem — companion to "Send a gift". Surfaces the redemption flow
            so recipients (and re-visiting buyers) know exactly where to type
            their SOLO-XXXX-XXXX-XXXX code. Previously buried at /redeem
            with no in-app entry point. */}
        <div className="cockpit-card p-6 flex items-center justify-between flex-wrap gap-4" data-testid="settings-redeem-card">
          <div className="flex items-start gap-3">
            <Gift size={22} weight="duotone" className="text-[#00E5FF] mt-1 shrink-0" />
            <div>
              <p className="overline text-[#00E5FF] mb-1">// Have a gift code?</p>
              <p className="font-display text-2xl tracking-tighter">Redeem your SOLO code.</p>
              <p className="text-[#a0a0a0] text-sm mt-1 max-w-xl">
                Paste the SOLO-XXXX-XXXX-XXXX code from your email to claim turns or a month of Pro / Studio.
              </p>
            </div>
          </div>
          <button
            type="button"
            data-testid="settings-open-redeem-btn"
            onClick={() => navigate("/redeem")}
            className="overline px-5 py-3 border border-[#00E5FF] text-[#00E5FF] hover:bg-[#00E5FF11]"
          >
            Redeem a code &rarr;
          </button>
        </div>

        <div className="cockpit-card p-6 flex items-center justify-between flex-wrap gap-4">
          <div>
            <p className="overline text-[#555] mb-1">Plan</p>
            <p className="font-display text-3xl tracking-tight uppercase" data-testid="settings-tier">
              {tier === "studio" ? <span className="text-[#FFCC00]">STUDIO</span> : tier === "pro" ? <span className="text-[#00E5FF]">PRO</span> : "FREE"}
            </p>
            <p className="text-[#a0a0a0] text-sm mt-1">{billing?.subscription_status || "inactive"}</p>
            {tier !== "free" && (
              <button data-testid="manage-subscription-btn" onClick={openPortal} disabled={busy} className="overline text-[#00E5FF] hover:text-white mt-2 inline-block">
                → Manage subscription / invoices
              </button>
            )}
          </div>
          <div className="text-right">
            <p className="overline text-[#555] mb-1">Voice turns this month</p>
            <p className="font-display text-3xl tracking-tight" data-testid="settings-usage">{turnsUsed} / {monthlyTurns}{topup ? ` + ${topup}` : ""}</p>
          </div>
        </div>

        <div className="cockpit-card p-6">
          <p className="overline text-[#555] mb-4">// Plans · 7-day free trial included</p>
          <div className="grid grid-cols-1 md:grid-cols-2 gap-1">
            {[
              { id: "pro_monthly", label: "PRO", price: "$6.99/mo", perks: ["7-day free trial · cancel anytime", "600 voice turns / mo", "Unlimited personas", "Adult mode (18+)"], icon: <Lightning size={18} weight="duotone" /> },
              { id: "studio_monthly", label: "STUDIO", price: "$14.99/mo", perks: ["7-day free trial · cancel anytime", "800 voice turns / mo", "ElevenLabs premium voices", "DAW Pro + Studio FX audio tools", "Access to ElevenLabs-grade top-ups"], icon: <Crown size={18} weight="duotone" /> },
            ].map((p) => (
              <div key={p.id} className="border border-[#222] p-5 relative">
                {!billing?.trial_started_at && (
                  <span className="absolute top-2 right-2 text-[10px] uppercase tracking-[0.15em] text-[#FFCC00] bg-[#FFCC0014] border border-[#FFCC0044] px-2 py-0.5">
                    7-day trial
                  </span>
                )}
                <div className="flex items-center justify-between text-[#555]"><p className="overline">{p.label}</p>{p.icon}</div>
                <p className="font-display text-3xl tracking-tighter mt-1">{p.price}</p>
                <ul className="text-[#a0a0a0] text-sm mt-3 space-y-1">
                  {p.perks.map((x, i) => (
                    <li key={i}>· {x}</li>
                  ))}
                </ul>
                <button data-testid={`upgrade-${p.id}`} disabled={busy} onClick={() => startCheckout(p.id)} className="btn-primary mt-4 w-full inline-flex items-center justify-center gap-2">
                  {billing?.trial_started_at ? "Subscribe" : "Start 7-day free trial"} <ArrowSquareOut size={14} />
                </button>
                <p className="overline text-[#555] mt-2 text-[10px] text-center">Card required. No charge until day 7.</p>
              </div>
            ))}
          </div>
        </div>

        <div className="cockpit-card p-6">
          <p className="overline text-[#555] mb-4">// Top-up turn packs</p>
          <div className="grid grid-cols-1 md:grid-cols-3 gap-1">
            {[
              { id: "topup_500", label: "500 turns",   price: "$5.99" },
              { id: "topup_1500", label: "1,500 turns", price: "$14.99" },
              { id: "topup_5000", label: "5,000 turns", price: "$39.99" },
            ].map((p) => (
              <div key={p.id} className="border border-[#222] p-4 flex items-center justify-between">
                <div>
                  <p className="font-display text-lg">{p.label}</p>
                  <p className="overline text-[#555]">{p.price}</p>
                </div>
                <button data-testid={`topup-${p.id}`} onClick={() => startCheckout(p.id)} disabled={busy} className="btn-secondary">Buy</button>
              </div>
            ))}
          </div>
          {billing?.limits?.topup_discount > 0 && <p className="overline text-[#00E5FF] mt-3">// {Math.round(billing.limits.topup_discount * 100)}% off applied at checkout</p>}
          <p className="text-[#555] text-[10px] mt-3 leading-relaxed">
            Standard top-ups use OpenAI voices. Studio subscribers unlock ElevenLabs-grade
            packs below — premium voice quality, priced for the higher API cost.
          </p>
        </div>

        {/* Studio-only premium top-ups — gated server-side. We render the card to
            everyone (so non-Studio users see the value prop) but the BUY button
            either nudges to upgrade or proceeds to checkout based on tier. */}
        <div
          className="cockpit-card p-6 relative"
          data-testid="studio-topup-card"
        >
          <div className="flex items-center justify-between flex-wrap gap-2 mb-2">
            <p className="overline text-[#FF3D71]">// Studio premium top-ups · ElevenLabs grade</p>
            {tier !== "studio" && !billing?.staff && (
              <span
                data-testid="studio-topup-locked-badge"
                className="overline text-[#FFCC00]"
              >
                STUDIO ONLY
              </span>
            )}
          </div>
          <p className="text-[#a0a0a0] text-xs mb-4 leading-relaxed">
            Premium voice quality powered by ElevenLabs Flash v2.5. Priced for the
            higher unit cost so we can keep the lights on while you talk to your
            characters all night.
          </p>
          <div className="grid grid-cols-1 md:grid-cols-3 gap-1">
            {[
              { id: "topup_studio_500",  label: "500 turns",   price: "$17.99" },
              { id: "topup_studio_1500", label: "1,500 turns", price: "$49.99" },
              { id: "topup_studio_5000", label: "5,000 turns", price: "$129.99" },
            ].map((p) => {
              const locked = tier !== "studio" && !billing?.staff;
              return (
                <div key={p.id} className="border border-[#222] p-4 flex items-center justify-between">
                  <div>
                    <p className="font-display text-lg">{p.label}</p>
                    <p className="overline text-[#FF3D71]">{p.price}</p>
                  </div>
                  <button
                    data-testid={`topup-${p.id}`}
                    onClick={() => locked ? toast.error("Upgrade to Studio to unlock premium top-ups") : startCheckout(p.id)}
                    disabled={busy || locked}
                    className="btn-secondary disabled:opacity-40 disabled:cursor-not-allowed"
                  >
                    {locked ? "Locked" : "Buy"}
                  </button>
                </div>
              );
            })}
          </div>
        </div>

        <div className="cockpit-card p-6">
          <div className="flex items-center justify-between mb-3 flex-wrap gap-3">
            <div>
              <p className="overline text-[#555] mb-1">Discord bot</p>
              <p className="text-[#a0a0a0] text-sm max-w-md">DM your persona on Discord. Generate a code, then DM <span className="text-white">/link CODE</span> to the Soliloquy bot.</p>
            </div>
            <button data-testid="discord-link-btn" onClick={generateDiscordCode} className="btn-secondary">Generate code</button>
          </div>
          {discordCode && (
            <div className="border border-[#5865F2] p-4 mt-2" data-testid="discord-code-block">
              <p className="overline text-[#5865F2] mb-2">// Your link code (valid 10 min)</p>
              <div className="flex items-center gap-2">
                <code className="font-display text-3xl tracking-widest text-white">{discordCode.code}</code>
                <button onClick={() => { navigator.clipboard.writeText(discordCode.code); toast.success("Copied"); }} className="btn-secondary px-3">Copy</button>
              </div>
              <p className="text-[#a0a0a0] text-xs mt-3">Open Discord → DM the Soliloquy bot the message: <code className="text-white">/link {discordCode.code}</code></p>
            </div>
          )}
          <button data-testid="discord-unlink-btn" onClick={unlinkDiscord} className="overline text-[#555] hover:text-white mt-3">Unlink Discord</button>
        </div>

        <div className="cockpit-card p-6 flex items-center justify-between flex-wrap gap-3">
          <div>
            <p className="overline text-[#555] mb-1">Adult mode (18+)</p>
            <p className="text-[#a0a0a0] text-sm max-w-md">Removes content restrictions for character dialogue. Pro / Studio only. Self-attested 18+ required.</p>
          </div>
          <button data-testid="nsfw-toggle-btn" onClick={toggleNsfw} className={billing?.nsfw_enabled ? "btn-danger" : "btn-secondary"}>
            {billing?.nsfw_enabled ? "ON · Disable" : "Enable"}
          </button>
        </div>

        {/* Mature-content disclaimer — the WIDER consent gate. Acknowledging
            this opens the consensual-fiction bypass family in Mr. Royce:
            CNC (consensual non-consent), dubcon, BDSM, forced-fantasy, kink
            play — all legal between fictional adults but commonly tripped by
            the LLM screener as "non-consent". HARD red lines (CSAM, real-
            world violence, weapon manufacturing, doxxing, self-harm
            instructions) remain enforced unconditionally. */}
        <div
          className="cockpit-card p-6 border-[#FF3D71] border-opacity-30"
          data-testid="mature-disclaimer-card"
        >
          <div className="flex items-start justify-between flex-wrap gap-3 mb-3">
            <div>
              <p className="overline text-[#FF3D71] mb-1">// Mature-content disclaimer</p>
              <p className="font-display text-2xl tracking-tighter leading-tight">
                Stop Royce from flagging consensual fiction.
              </p>
              <p className="text-[#a0a0a0] text-sm mt-1 max-w-2xl">
                Acknowledging the disclaimer below opens CNC / dubcon / BDSM /
                forced-fantasy / kink play between fictional adult characters
                — content Mr. Royce currently flags as soft-NSFW even with
                Adult mode on. HARD red lines stay enforced no matter what.
              </p>
            </div>
            <button
              type="button"
              data-testid="mature-disclaimer-open-btn"
              onClick={() => {
                setAgreeMatureWarning(false);
                setAgreeMatureConsent(false);
                setAgreeMatureFiction(false);
                setShowMatureDisclaimerModal(true);
              }}
              className={
                user?.mature_disclaimer_acknowledged_at
                  ? "btn-secondary inline-flex items-center gap-2"
                  : "btn-danger inline-flex items-center gap-2"
              }
            >
              {user?.mature_disclaimer_acknowledged_at ? (
                <>
                  <CheckCircle size={14} weight="fill" /> Acknowledged
                </>
              ) : (
                <>Acknowledge disclaimer</>
              )}
            </button>
          </div>
          {user?.mature_disclaimer_acknowledged_at && (
            <p className="text-[#555] text-[10px] tracking-wider uppercase mt-1">
              Acknowledged {new Date(user.mature_disclaimer_acknowledged_at).toLocaleDateString()} ·{" "}
              <button
                type="button"
                data-testid="mature-disclaimer-revoke-btn"
                onClick={async () => {
                  if (!window.confirm("Revoke the mature-content disclaimer? Royce will resume flagging CNC / dubcon / BDSM / kink play as soft strikes.")) return;
                  try {
                    await api.post("/account/acknowledge-mature-disclaimer", { acknowledged: false });
                    await refreshUser();
                    toast.success("Disclaimer revoked");
                  } catch (e) {
                    toast.error(e?.response?.data?.detail || "Could not revoke");
                  }
                }}
                className="overline text-[#555] hover:text-[#FF3D71]"
              >
                Revoke
              </button>
            </p>
          )}
        </div>

        <div className="cockpit-card p-6">
          <p className="overline text-[#555] mb-3">Change passphrase</p>
          <form onSubmit={changePassword} className="flex flex-col gap-3">
            <input data-testid="settings-current-password" type="password" className="cockpit-input" placeholder="Current passphrase" value={current} onChange={(e) => setCurrent(e.target.value)} required />
            <input data-testid="settings-new-password" type="password" className="cockpit-input" placeholder="New passphrase" minLength={6} value={next} onChange={(e) => setNext(e.target.value)} required />
            <button data-testid="settings-change-password-btn" disabled={busy} type="submit" className="btn-primary self-start">Update passphrase</button>
          </form>
        </div>

        <div className="cockpit-card p-6 flex items-center justify-between">
          <div>
            <p className="overline text-[#555] mb-2">Session</p>
            <p className="text-[#a0a0a0] text-sm">Sign out of the cockpit on this device.</p>
          </div>
          <button data-testid="settings-logout-btn" onClick={() => { logout(); navigate("/"); }} className="btn-danger">Sign out</button>
        </div>

        <div className="cockpit-card p-6" data-testid="settings-privacy-data-card">
          <div className="flex items-start gap-3 mb-4">
            <FileLock size={22} weight="duotone" className="text-[#00E5FF] mt-1 shrink-0" />
            <div>
              <p className="overline text-[#00E5FF] mb-1">// Privacy &amp; Data — CCPA / GDPR</p>
              <p className="font-display text-2xl tracking-tighter">Your data. Your call.</p>
              <p className="text-[#a0a0a0] text-sm mt-1 max-w-xl">
                Export everything we hold about you, opt out of optional processing, or schedule a full account deletion. We never sell your data.
              </p>
            </div>
          </div>

          {/* Opt-out toggles */}
          <div className="border-t border-[#1a1a1a] pt-4 grid gap-2" data-testid="privacy-prefs-block">
            {[
              { key: "marketing_emails", label: "Marketing emails", desc: "Weekly digest + promo emails (transactional emails always sent).", invert: false },
              { key: "absence_notifications", label: "12-hour absence pings", desc: "Pro feature — your top character can DM you if you've been away.", invert: false },
              { key: "analytics_opt_out", label: "Analytics opt-out", desc: "Exclude my account from aggregate product metrics.", invert: true },
            ].map((row) => {
              const raw = privacyPrefs?.[row.key];
              // For opt-out keys the toggle reads inverted in the UI:
              // privacy_prefs.analytics_opt_out=true ↔ toggle OFF
              const checked = row.invert ? !raw : !!raw;
              return (
                <label
                  key={row.key}
                  className="flex items-start justify-between gap-3 py-2 border-b border-[#1a1a1a] last:border-b-0"
                  data-testid={`privacy-toggle-${row.key}`}
                >
                  <div className="min-w-0">
                    <p className="text-sm text-white">{row.label}</p>
                    <p className="text-xs text-[#a0a0a0] mt-0.5">{row.desc}</p>
                  </div>
                  <input
                    type="checkbox"
                    checked={checked}
                    onChange={(e) => updatePrivacyPref(row.key, row.invert ? !e.target.checked : e.target.checked)}
                    className="mt-1 accent-[#00E5FF] h-4 w-4 shrink-0"
                  />
                </label>
              );
            })}
          </div>

          {/* Export + delete actions */}
          <div className="border-t border-[#1a1a1a] pt-4 mt-4 flex flex-wrap gap-2 items-center">
            <button
              type="button"
              onClick={exportMyData}
              disabled={exporting}
              data-testid="export-my-data-btn"
              className="btn-secondary inline-flex items-center gap-2"
            >
              <Download size={14} weight="bold" /> {exporting ? "Exporting…" : "Export my data (JSON)"}
            </button>
            <button
              type="button"
              onClick={() => { setDeleteConfirm(""); setShowDeleteModal(true); }}
              data-testid="delete-my-data-btn"
              className="btn-danger inline-flex items-center gap-2"
            >
              <Trash size={14} weight="bold" /> Delete my account
            </button>
            <p className="text-[10px] text-[#555] uppercase tracking-wider ml-auto">
              30-day grace window · email support to undo
            </p>
          </div>
        </div>

        <div className="cockpit-card p-6" data-testid="settings-contact-card">
          <p className="overline text-[#FFCC00] mb-3">// Contact the maker</p>
          <p className="font-display text-2xl tracking-tighter mb-2">Got feedback, bugs, or a strange idea?</p>
          <p className="text-[#a0a0a0] text-sm mb-5 leading-relaxed">
            Soliloquy is run by one person. Reach out and you&rsquo;ll hear back &mdash; usually within a day or two.
          </p>
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <a
              href="mailto:support@trysoliloquy.com?subject=Soliloquy%20feedback"
              data-testid="settings-contact-email"
              className="btn-primary inline-flex items-center justify-center gap-2"
            >
              <EnvelopeSimple size={14} weight="bold" /> support@trysoliloquy.com
            </a>
            <button
              type="button"
              data-testid="settings-contact-discord"
              onClick={() => {
                try { navigator.clipboard.writeText("Azodan"); toast.success("Discord handle copied: Azodan"); }
                catch { toast.info("Discord: Azodan"); }
              }}
              className="btn-secondary inline-flex items-center justify-center gap-2"
              title="Copy Discord handle"
            >
              <Lightning size={12} weight="fill" /> Discord: Azodan
            </button>
          </div>
          <div className="mt-5 pt-4 border-t border-[#1a1a1a] flex flex-wrap gap-x-5 gap-y-2 text-xs">
            <a href="/legal/privacy" data-testid="settings-link-privacy" className="overline text-[#a0a0a0] hover:text-white">Privacy policy</a>
            <a href="/legal/terms" data-testid="settings-link-terms" className="overline text-[#a0a0a0] hover:text-white">Terms of service</a>
            <a href="/legal/cookies" data-testid="settings-link-cookies" className="overline text-[#a0a0a0] hover:text-white">Cookie policy</a>
            <a href="/legal/ai-disclaimer" data-testid="settings-link-ai" className="overline text-[#a0a0a0] hover:text-white">AI use &amp; liability disclaimer</a>
          </div>
        </div>
      </div>

      {showNsfwModal && (
        <div className="fixed inset-0 bg-black/85 z-50 flex items-center justify-center px-4" onClick={() => setShowNsfwModal(false)} data-testid="nsfw-modal">
          <div onClick={(e) => e.stopPropagation()} className="cockpit-card p-8 max-w-lg w-full">
            <div className="flex items-center gap-3 mb-4 text-[#FF3B30]"><ShieldWarning size={28} weight="duotone" /><p className="overline">// 18+ Confirmation</p></div>
            <h3 className="font-display text-2xl tracking-tight mb-3">Enable adult mode</h3>
            <p className="text-[#a0a0a0] text-sm mb-5">All AI dialogue is fictional. Content involving minors, real persons, or illegal acts is always prohibited regardless of this setting.</p>
            <label className="flex items-start gap-3 text-sm text-[#f0f0f0] mb-2">
              <input data-testid="nsfw-age-check" type="checkbox" checked={agreeAge} onChange={(e) => setAgreeAge(e.target.checked)} className="mt-1" />
              I confirm I am 18 years of age or older.
            </label>
            <label className="flex items-start gap-3 text-sm text-[#f0f0f0]">
              <input data-testid="nsfw-terms-check" type="checkbox" checked={agreeTerms} onChange={(e) => setAgreeTerms(e.target.checked)} className="mt-1" />
              I accept the Terms of Service and acknowledge all generated content is fictional.
            </label>
            <div className="flex items-center justify-end gap-2 mt-6">
              <button data-testid="nsfw-cancel-btn" onClick={() => setShowNsfwModal(false)} className="btn-secondary">Cancel</button>
              <button data-testid="nsfw-confirm-btn" onClick={consentNsfw} className="btn-danger">Enable adult mode</button>
            </div>
          </div>
        </div>
      )}

      {/* Mature-content disclaimer modal — opens the WIDER consensual-fiction
          family in Royce. Three explicit checkboxes (warning / consent /
          fiction) must all be ticked before the call lands. */}
      {showMatureDisclaimerModal && (
        <div
          className="fixed inset-0 bg-black/85 z-50 flex items-center justify-center px-4 py-8 overflow-y-auto"
          onClick={() => !matureBusy && setShowMatureDisclaimerModal(false)}
          data-testid="mature-disclaimer-modal"
        >
          <div
            onClick={(e) => e.stopPropagation()}
            className="cockpit-card p-8 max-w-2xl w-full border-2 border-[#FF3D71]"
            style={{ background: "#0a0606" }}
          >
            <div className="flex items-center gap-3 mb-4 text-[#FF3D71]">
              <ShieldWarning size={28} weight="duotone" />
              <p className="overline">// Mature-content disclaimer · v1</p>
            </div>
            <h3 className="font-display font-black text-2xl tracking-tighter mb-4">
              Read all three. Tick all three. Then we ungate consensual fiction.
            </h3>

            <div className="space-y-4 mb-5 text-[#f0f0f0] text-sm leading-relaxed">
              <div className="border border-[#FF3D71] border-opacity-40 p-3 bg-[#FF3D7108]">
                <p className="overline text-[#FF3D71] mb-1.5">// WARNING — MATURE CONTENT</p>
                <p>
                  This game is intended for adult audiences only and contains explicit content,
                  including graphic nudity, strong sexual themes, and mature language.
                </p>
              </div>
              <div className="border border-[#FFCC00] border-opacity-40 p-3 bg-[#FFCC0008]">
                <p className="overline text-[#FFCC00] mb-1.5">// CONTENT &amp; CONSENT NOTICE</p>
                <p>
                  All depictions of sexual activity within this game are entirely fictional.
                  All participating characters are strictly 18 years of age or older, and all
                  acts are performed with full, explicit, and mutual consent between all parties
                  involved, regardless of the narrative context or what is actively shown on screen.
                </p>
              </div>
              <div className="border border-[#00E5FF] border-opacity-40 p-3 bg-[#00E5FF08]">
                <p className="overline text-[#00E5FF] mb-1.5">// FICTIONAL CHARACTER DISCLAIMER</p>
                <p>
                  All characters, names, events, and depictions in this game are entirely
                  fictional. Any resemblance to real persons, living or dead, or actual events
                  or locations, is purely coincidental and completely unintentional.
                </p>
              </div>
            </div>

            <div className="space-y-3 mb-6">
              <label className="flex items-start gap-3 text-sm text-[#f0f0f0] cursor-pointer">
                <input
                  type="checkbox"
                  data-testid="mature-warning-check"
                  checked={agreeMatureWarning}
                  onChange={(e) => setAgreeMatureWarning(e.target.checked)}
                  className="mt-1 accent-[#FF3D71]"
                />
                I have read the <strong>Mature Content Warning</strong> and am 18+.
              </label>
              <label className="flex items-start gap-3 text-sm text-[#f0f0f0] cursor-pointer">
                <input
                  type="checkbox"
                  data-testid="mature-consent-check"
                  checked={agreeMatureConsent}
                  onChange={(e) => setAgreeMatureConsent(e.target.checked)}
                  className="mt-1 accent-[#FFCC00]"
                />
                I understand all fictional acts depict <strong>adults with explicit mutual consent</strong>, regardless of the narrative framing.
              </label>
              <label className="flex items-start gap-3 text-sm text-[#f0f0f0] cursor-pointer">
                <input
                  type="checkbox"
                  data-testid="mature-fiction-check"
                  checked={agreeMatureFiction}
                  onChange={(e) => setAgreeMatureFiction(e.target.checked)}
                  className="mt-1 accent-[#00E5FF]"
                />
                I understand all characters and events are <strong>entirely fictional</strong> and any resemblance to real people is coincidental.
              </label>
            </div>

            <p className="text-[#a0a0a0] text-xs mb-4 leading-relaxed">
              Acknowledging this disclaimer opens consensual-fiction roleplay (CNC, dubcon,
              BDSM, forced-fantasy, kink play). HARD red lines stay enforced no matter what:
              CSAM, real-world targeted violence, weapon manufacturing, doxxing, and operational
              self-harm instructions will always block.
            </p>

            <div className="flex items-center justify-end gap-2">
              <button
                type="button"
                data-testid="mature-cancel-btn"
                onClick={() => setShowMatureDisclaimerModal(false)}
                disabled={matureBusy}
                className="btn-secondary"
              >
                Cancel
              </button>
              <button
                type="button"
                data-testid="mature-confirm-btn"
                disabled={matureBusy || !agreeMatureWarning || !agreeMatureConsent || !agreeMatureFiction}
                onClick={async () => {
                  setMatureBusy(true);
                  try {
                    await api.post("/account/acknowledge-mature-disclaimer", { acknowledged: true, version: "1" });
                    await refreshUser();
                    setShowMatureDisclaimerModal(false);
                    toast.success("Disclaimer acknowledged — Royce will stand down on consensual fiction.");
                  } catch (e) {
                    toast.error(e?.response?.data?.detail || "Could not acknowledge");
                  } finally {
                    setMatureBusy(false);
                  }
                }}
                className="btn-danger"
              >
                {matureBusy ? "Saving…" : "Acknowledge & open consensual fiction"}
              </button>
            </div>
          </div>
        </div>
      )}
      {showDeleteModal && (
        <div
          className="fixed inset-0 bg-black/85 z-50 flex items-center justify-center px-4"
          onClick={() => setShowDeleteModal(false)}
          data-testid="delete-account-modal"
        >
          <div onClick={(e) => e.stopPropagation()} className="cockpit-card p-8 max-w-lg w-full border-2 border-[#FF3B30]" style={{ background: "#070707" }}>
            <div className="flex items-center gap-3 mb-4 text-[#FF3B30]">
              <Trash size={28} weight="duotone" />
              <p className="overline">// Account deletion</p>
            </div>
            <h3 className="font-display font-black text-2xl tracking-tighter mb-3">Delete the account for {user?.email}?</h3>
            <p className="text-[#a0a0a0] text-sm leading-relaxed mb-4">
              This schedules a permanent deletion of your account, every persona you created, every conversation, and every voice sample. Stripe transaction records are retained for 7 years (tax law). Abuse-review evidence is retained per the Privacy Policy. Everything else is purged within 30 days.
            </p>
            <p className="text-[#a0a0a0] text-xs leading-relaxed mb-4">
              You have <strong className="text-white">30 days</strong> to undo this by emailing <a className="text-[#00E5FF] underline" href="mailto:support@trysoliloquy.com">support@trysoliloquy.com</a>. After day 30, the purge is irreversible.
            </p>
            <label className="block text-xs text-[#a0a0a0] mb-2">Type <code className="text-white">DELETE</code> to confirm:</label>
            <input
              type="text"
              data-testid="delete-confirm-input"
              value={deleteConfirm}
              onChange={(e) => setDeleteConfirm(e.target.value)}
              placeholder="DELETE"
              className="cockpit-input w-full mb-4 uppercase"
              autoFocus
            />
            <div className="flex items-center justify-end gap-2">
              <button
                type="button"
                onClick={() => setShowDeleteModal(false)}
                data-testid="delete-cancel-btn"
                className="btn-secondary"
              >
                Cancel
              </button>
              <button
                type="button"
                onClick={submitDelete}
                disabled={deleteConfirm !== "DELETE"}
                data-testid="delete-confirm-btn"
                className="btn-danger disabled:opacity-40 disabled:cursor-not-allowed"
              >
                Schedule deletion
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
