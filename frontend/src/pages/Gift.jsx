import React, { useEffect, useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { toast } from "sonner";
import { Gift, ArrowRight, Copy, Envelope, Sparkle, Crown } from "@phosphor-icons/react";
import api from "../lib/api";
import { useAuth } from "../contexts/AuthContext";

const formatPrice = (n) => `$${Number(n).toFixed(2)}`;

export default function GiftPage() {
  const { user } = useAuth();
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const sessionId = params.get("session_id");  // present after Stripe success redirect
  const [packs, setPacks] = useState({ turns: [], subscriptions: [] });
  const [selected, setSelected] = useState("gift_pro_1m");
  const [recipientEmail, setRecipientEmail] = useState("");
  const [recipientName, setRecipientName] = useState("");
  const [senderName, setSenderName] = useState(user?.display_name || "");
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  // Past gifts the buyer has already sent (recent first)
  const [history, setHistory] = useState([]);
  // After Stripe checkout success — poll until we have the minted code
  const [successGift, setSuccessGift] = useState(null);
  const [successPolling, setSuccessPolling] = useState(false);

  useEffect(() => {
    api.get("/gifts/packages").then(({ data }) => setPacks(data)).catch(() => {});
    api.get("/gifts/mine").then(({ data }) => setHistory(data || [])).catch(() => {});
  }, []);

  // /app/gift?canceled=1 — buyer aborted Stripe; reassure them.
  useEffect(() => {
    if (params.get("canceled")) {
      toast("Checkout canceled — nothing was charged.", { duration: 4000 });
    }
  }, [params]);

  // /app/gift/success?session_id=… — Stripe redirected back. Poll the status
  // endpoint until the webhook mints the code (usually <2s, but the poll
  // is also our backstop if the webhook is delayed).
  useEffect(() => {
    if (!sessionId) return;
    let cancelled = false;
    let attempts = 0;
    setSuccessPolling(true);
    const tick = async () => {
      attempts += 1;
      try {
        const { data } = await api.get(`/gifts/checkout/status/${sessionId}`);
        if (cancelled) return;
        if (data?.code) {
          setSuccessGift(data);
          setSuccessPolling(false);
          // refresh history list to include the new row
          api.get("/gifts/mine").then(({ data: rows }) => setHistory(rows || [])).catch(() => {});
          return;
        }
      } catch {
        // ignore — keep polling
      }
      if (!cancelled && attempts < 10) {
        setTimeout(tick, 1500);
      } else if (!cancelled) {
        setSuccessPolling(false);
      }
    };
    tick();
    return () => { cancelled = true; };
  }, [sessionId]);

  const checkout = async (e) => {
    e?.preventDefault?.();
    if (busy) return;
    if (!recipientEmail) {
      toast.error("Recipient email is required");
      return;
    }
    setBusy(true);
    try {
      const { data } = await api.post("/gifts/checkout", {
        package_id: selected,
        recipient_email: recipientEmail.trim(),
        recipient_name: recipientName.trim(),
        sender_name: senderName.trim(),
        message: message.trim(),
        origin_url: window.location.origin,
      });
      if (data?.url) {
        window.location.href = data.url;
      } else {
        toast.error("Could not start checkout");
      }
    } catch (err) {
      toast.error(err?.response?.data?.detail || "Failed to start checkout");
    } finally {
      setBusy(false);
    }
  };

  const copyCode = (code) => {
    navigator.clipboard?.writeText(code);
    toast.success(`Code ${code} copied`);
  };

  const resendEmail = async (code) => {
    try {
      await api.post(`/gifts/resend/${encodeURIComponent(code)}`);
      toast.success("Gift email resent");
    } catch (err) {
      toast.error(err?.response?.data?.detail || "Resend failed");
    }
  };

  const SkuCard = ({ pack }) => {
    const isStudio = pack.tier === "studio";
    const isSub = pack.kind === "subscription";
    const active = selected === pack.id;
    return (
      <button
        type="button"
        onClick={() => setSelected(pack.id)}
        data-testid={`gift-sku-${pack.id}`}
        className={`text-left p-5 border transition-all ${
          active
            ? "border-[#00E5FF] bg-[#00E5FF0d]"
            : "border-[#222] bg-[#0a0a0a] hover:border-[#444]"
        }`}
      >
        <div className="flex items-start justify-between gap-3 mb-3">
          <div>
            <p className="overline text-[#a0a0a0] mb-1">
              {isSub ? `${pack.tier_months}-MONTH ${pack.tier?.toUpperCase()}` : "TURN PACK"}
            </p>
            <p className="font-display tracking-tighter text-2xl">{pack.label.replace(" gift", "")}</p>
          </div>
          {isStudio && <Crown size={20} weight="fill" className="text-[#FFCC00] shrink-0" />}
          {!isStudio && isSub && <Sparkle size={20} weight="fill" className="text-[#00E5FF] shrink-0" />}
        </div>
        <p className="font-display text-3xl tracking-tighter">{formatPrice(pack.amount)}</p>
        <p className="text-[11px] text-[#666] mt-2 tracking-wide">
          {pack.turns.toLocaleString()} voice turns
        </p>
      </button>
    );
  };

  return (
    <div className="p-6 md:p-10 max-w-5xl" data-testid="gift-page">
      <div className="flex items-center gap-3 mb-2">
        <Gift size={28} weight="fill" className="text-[#FFCC00]" />
        <p className="overline text-[#a0a0a0]">// Wrap a scene partner</p>
      </div>
      <h1 className="font-display font-black tracking-tighter text-5xl mb-3">
        Send a Soliloquy gift.
      </h1>
      <p className="text-[#a0a0a0] text-sm max-w-2xl mb-10">
        For voice-acting friends, your dungeon-master, a sales rep who would benefit from drilling against a real customer. Pick a pack, write a note, we'll deliver the redemption code to their inbox in 30 seconds. Codes are good for <span className="text-[#f0f0f0]">5 years</span>.
      </p>

      {/* Post-Stripe success — show the minted code + a CTA to send another */}
      {sessionId && (
        <div className="mb-10 border border-[#00E5FF] bg-[#00E5FF0d] p-6" data-testid="gift-success-block">
          {successPolling && !successGift && (
            <div>
              <p className="overline text-[#a0a0a0] mb-2">// Wrapping your gift…</p>
              <p className="text-[#a0a0a0] text-sm">Stripe just confirmed the payment. Minting the code &amp; emailing the recipient. This usually takes 2-3 seconds.</p>
            </div>
          )}
          {successGift && (
            <div>
              <p className="overline text-[#00E5FF] mb-2">// Sent</p>
              <p className="font-display tracking-tighter text-3xl mb-3">Gift on the way to {successGift.recipient_email}.</p>
              <div className="my-4 bg-[#0a0a0a] border border-[#222] p-4">
                <p className="overline text-[#a0a0a0] mb-1">// Code (also in their email)</p>
                <p className="font-mono tracking-[0.18em] text-[#00E5FF] text-xl" data-testid="gift-success-code">{successGift.code}</p>
              </div>
              <p className="text-xs text-[#a0a0a0] mb-4">Valid for 5 years &middot; one-time use. You'll get an email when they redeem it.</p>
              <div className="flex gap-3">
                <button
                  type="button"
                  onClick={() => { navigator.clipboard?.writeText(successGift.code); toast.success("Code copied"); }}
                  data-testid="gift-success-copy-btn"
                  className="text-[10px] tracking-wider uppercase px-4 py-2 border border-[#222] hover:border-[#444]"
                >
                  Copy code
                </button>
                <button
                  type="button"
                  onClick={() => navigate("/app/gift")}
                  data-testid="gift-success-send-another-btn"
                  className="text-[10px] tracking-wider uppercase px-4 py-2 bg-[#f0f0f0] text-[#050505] border border-[#f0f0f0] hover:bg-[#FFCC00] hover:border-[#FFCC00]"
                >
                  Send another
                </button>
              </div>
            </div>
          )}
          {!successPolling && !successGift && (
            <div>
              <p className="overline text-[#FF3B30] mb-2">// Held up</p>
              <p className="text-[#a0a0a0] text-sm">Payment confirmed but the gift email is still queued. Refresh in a minute, or find it under &ldquo;Gifts you've sent&rdquo; below.</p>
            </div>
          )}
        </div>
      )}

      <form onSubmit={checkout} className="space-y-10">
        {/* Subscription gifts — Path C */}
        <section>
          <p className="overline text-[#FFCC00] mb-4">// Subscription months</p>
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
            {packs.subscriptions.map((p) => <SkuCard key={p.id} pack={p} />)}
          </div>
        </section>

        {/* Turn-only gifts — Path A */}
        <section>
          <p className="overline text-[#00E5FF] mb-4">// Turn packs</p>
          <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
            {packs.turns.map((p) => <SkuCard key={p.id} pack={p} />)}
          </div>
        </section>

        {/* Wrapping */}
        <section className="border border-[#222] bg-[#0a0a0a] p-6">
          <p className="overline text-[#a0a0a0] mb-5">// Gift wrap</p>
          <div className="grid grid-cols-1 md:grid-cols-2 gap-5">
            <label className="block">
              <span className="text-[11px] text-[#a0a0a0] tracking-wider uppercase">Recipient email *</span>
              <input
                type="email"
                required
                value={recipientEmail}
                onChange={(e) => setRecipientEmail(e.target.value)}
                placeholder="friend@example.com"
                data-testid="gift-recipient-email-input"
                className="mt-2 w-full bg-[#050505] border border-[#222] focus:border-[#00E5FF] outline-none p-3 text-sm text-[#f0f0f0]"
              />
            </label>
            <label className="block">
              <span className="text-[11px] text-[#a0a0a0] tracking-wider uppercase">Recipient name (optional)</span>
              <input
                type="text"
                maxLength={80}
                value={recipientName}
                onChange={(e) => setRecipientName(e.target.value)}
                placeholder="Jamie"
                data-testid="gift-recipient-name-input"
                className="mt-2 w-full bg-[#050505] border border-[#222] focus:border-[#00E5FF] outline-none p-3 text-sm text-[#f0f0f0]"
              />
            </label>
            <label className="block md:col-span-2">
              <span className="text-[11px] text-[#a0a0a0] tracking-wider uppercase">Your name (shows in their email)</span>
              <input
                type="text"
                maxLength={80}
                value={senderName}
                onChange={(e) => setSenderName(e.target.value)}
                placeholder={user?.display_name || "Soliloquy operator"}
                data-testid="gift-sender-name-input"
                className="mt-2 w-full bg-[#050505] border border-[#222] focus:border-[#00E5FF] outline-none p-3 text-sm text-[#f0f0f0]"
              />
            </label>
            <label className="block md:col-span-2">
              <span className="text-[11px] text-[#a0a0a0] tracking-wider uppercase">
                Personal note <span className="text-[#555] normal-case tracking-normal">— optional, up to 500 chars</span>
              </span>
              <textarea
                maxLength={500}
                value={message}
                onChange={(e) => setMessage(e.target.value)}
                rows={3}
                placeholder="Happy birthday — go run that voice-acting monologue at 2am like you always say you want to."
                data-testid="gift-message-input"
                className="mt-2 w-full bg-[#050505] border border-[#222] focus:border-[#00E5FF] outline-none p-3 text-sm text-[#f0f0f0] resize-none"
              />
              <span className="block text-[10px] text-[#555] mt-1 text-right">{message.length}/500</span>
            </label>
          </div>
        </section>

        <div className="flex items-center justify-between pt-2 border-t border-[#222]">
          <p className="text-xs text-[#666] max-w-md">
            Your card is charged once. The recipient gets an email with the code &amp; redemption link. Good for 5 years.
          </p>
          <button
            type="submit"
            disabled={busy}
            data-testid="gift-checkout-btn"
            className="inline-flex items-center gap-2 px-6 py-3 bg-[#f0f0f0] text-[#050505] text-xs tracking-[0.18em] uppercase font-bold border border-[#f0f0f0] hover:bg-[#FFCC00] hover:border-[#FFCC00] disabled:opacity-50 transition-colors"
          >
            {busy ? "Opening Stripe…" : "Wrap & send"} <ArrowRight size={14} weight="bold" />
          </button>
        </div>
      </form>

      {/* History */}
      {history.length > 0 && (
        <section className="mt-16" data-testid="gift-history-section">
          <p className="overline text-[#a0a0a0] mb-4">// Gifts you've sent</p>
          <div className="border border-[#222] divide-y divide-[#1a1a1a]">
            {history.map((g) => (
              <div key={g.stripe_session_id} className="p-4 grid grid-cols-1 md:grid-cols-12 gap-3 items-center text-sm" data-testid={`gift-history-row-${g.code || "pending"}`}>
                <div className="md:col-span-3">
                  <p className="text-[#a0a0a0] text-[11px] tracking-wider uppercase">{g.recipient_email}</p>
                  {g.code && <p className="font-mono text-[#00E5FF] mt-1 text-xs">{g.code}</p>}
                </div>
                <div className="md:col-span-3 text-[#a0a0a0] text-xs">
                  {g.kind === "subscription" ? `${(g.tier || "").toUpperCase()} · ${g.tier_months} mo` : `${g.turns?.toLocaleString()} turns`}
                  {" "}· {formatPrice(g.amount)}
                </div>
                <div className="md:col-span-2">
                  <span
                    className={`overline ${
                      g.status === "redeemed"
                        ? "text-[#00E5FF]"
                        : g.status === "paid"
                        ? "text-[#FFCC00]"
                        : "text-[#666]"
                    }`}
                    data-testid={`gift-status-${g.code || "pending"}`}
                  >
                    {g.status === "paid" ? "AWAITING" : g.status.toUpperCase()}
                  </span>
                </div>
                <div className="md:col-span-4 flex gap-2 justify-end">
                  {g.code && g.status === "paid" && (
                    <>
                      <button
                        type="button"
                        onClick={() => copyCode(g.code)}
                        data-testid={`gift-copy-${g.code}`}
                        className="text-[10px] tracking-wider uppercase px-3 py-2 border border-[#222] hover:border-[#444] inline-flex items-center gap-1"
                      >
                        <Copy size={11} weight="bold" /> Copy
                      </button>
                      <button
                        type="button"
                        onClick={() => resendEmail(g.code)}
                        data-testid={`gift-resend-${g.code}`}
                        className="text-[10px] tracking-wider uppercase px-3 py-2 border border-[#222] hover:border-[#444] inline-flex items-center gap-1"
                      >
                        <Envelope size={11} weight="bold" /> Resend
                      </button>
                    </>
                  )}
                </div>
              </div>
            ))}
          </div>
        </section>
      )}
    </div>
  );
}
