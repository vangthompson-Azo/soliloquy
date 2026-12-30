import React, { useEffect, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { toast } from "sonner";
import { Gift, ArrowRight, CheckCircle, X, Crown, Sparkle } from "@phosphor-icons/react";
import api from "../lib/api";
import { useAuth } from "../contexts/AuthContext";

/** Public redemption page. Anyone with a code can land here (logged in or not).
 *  Flow:
 *   1. Code prefilled from /redeem?code=…  or  typed into the input.
 *   2. We call GET /gifts/preview/{code} (PUBLIC) to show what's wrapped.
 *   3. If user is NOT logged in, we route them to /auth?redirect=/redeem?code=…
 *      so they can sign up / sign in and come right back.
 *   4. POST /gifts/redeem applies the gift to their account.
 */
export default function Redeem() {
  const { user, loading: authLoading } = useAuth();
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const initialCode = (params.get("code") || "").toUpperCase();
  const [code, setCode] = useState(initialCode);
  const [preview, setPreview] = useState(null);
  const [previewLoading, setPreviewLoading] = useState(false);
  const [redeeming, setRedeeming] = useState(false);
  const [result, setResult] = useState(null);

  // Auto-preview if we landed with ?code= in the URL.
  useEffect(() => {
    if (initialCode) {
      runPreview(initialCode);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const runPreview = async (raw) => {
    const c = (raw || code).toUpperCase().trim();
    if (!c) {
      toast.error("Enter a code first");
      return;
    }
    setPreviewLoading(true);
    setPreview(null);
    try {
      const { data } = await api.get(`/gifts/preview/${encodeURIComponent(c)}`);
      setPreview(data);
    } catch (err) {
      toast.error(err?.response?.data?.detail || "Code not found");
    } finally {
      setPreviewLoading(false);
    }
  };

  const redeem = async () => {
    const c = code.toUpperCase().trim();
    if (!c || !preview) return;
    if (!user) {
      // Push them through auth, come back to this exact code.
      navigate(`/auth?redirect=${encodeURIComponent(`/redeem?code=${c}`)}`);
      return;
    }
    setRedeeming(true);
    try {
      const { data } = await api.post("/gifts/redeem", { code: c });
      setResult(data);
      toast.success("Gift redeemed!");
    } catch (err) {
      toast.error(err?.response?.data?.detail || "Could not redeem");
    } finally {
      setRedeeming(false);
    }
  };

  const giftDescription = (p) => {
    if (!p) return "";
    if (p.kind === "subscription") {
      const tier = (p.tier || "").toUpperCase();
      const months = p.tier_months || 1;
      return `${tier} access · ${months} month${months > 1 ? "s" : ""} (${(p.turns || 0).toLocaleString()} turns)`;
    }
    return `${(p.turns || 0).toLocaleString()} voice turns`;
  };

  return (
    <div className="min-h-screen bg-[#050505] text-[#f0f0f0] flex items-start justify-center px-4 py-16">
      <div className="w-full max-w-xl" data-testid="redeem-page">
        <div className="flex items-center gap-3 mb-2">
          <Gift size={28} weight="fill" className="text-[#FFCC00]" />
          <p className="overline text-[#a0a0a0]">// Incoming transmission</p>
        </div>
        <h1 className="font-display font-black tracking-tighter text-5xl mb-3">Redeem your gift.</h1>
        <p className="text-[#a0a0a0] text-sm mb-8">
          Got a SOLO-XXXX-XXXX-XXXX code? Paste it below. Already pre-filled if you arrived from the gift email.
        </p>

        {!result && (
          <div className="border border-[#222] bg-[#0a0a0a] p-6">
            <label className="block">
              <span className="text-[11px] text-[#a0a0a0] tracking-wider uppercase">Gift code</span>
              <div className="mt-2 flex gap-2">
                <input
                  type="text"
                  value={code}
                  onChange={(e) => setCode(e.target.value.toUpperCase())}
                  onKeyDown={(e) => e.key === "Enter" && runPreview()}
                  placeholder="SOLO-XXXX-XXXX-XXXX"
                  data-testid="redeem-code-input"
                  className="flex-1 bg-[#050505] border border-[#222] focus:border-[#00E5FF] outline-none p-3 text-sm font-mono tracking-[0.18em] text-[#00E5FF] uppercase"
                />
                <button
                  type="button"
                  onClick={() => runPreview()}
                  disabled={previewLoading}
                  data-testid="redeem-preview-btn"
                  className="px-5 text-xs tracking-[0.18em] uppercase font-bold border border-[#222] hover:border-[#444] disabled:opacity-50"
                >
                  {previewLoading ? "…" : "Check"}
                </button>
              </div>
            </label>

            {/* Preview block */}
            {preview && preview.status !== "redeemed" && preview.status !== "expired" && (
              <div className="mt-6 border border-[#00E5FF33] bg-[#00E5FF0d] p-5" data-testid="redeem-preview-block">
                <div className="flex items-start gap-3 mb-3">
                  {preview.kind === "subscription" && preview.tier === "studio" && <Crown size={22} weight="fill" className="text-[#FFCC00]" />}
                  {preview.kind === "subscription" && preview.tier !== "studio" && <Sparkle size={22} weight="fill" className="text-[#00E5FF]" />}
                  {preview.kind === "turns" && <Gift size={22} weight="fill" className="text-[#FFCC00]" />}
                  <div>
                    <p className="overline text-[#a0a0a0]">// From {preview.sender_name}</p>
                    <p className="font-display tracking-tighter text-2xl mt-1" data-testid="redeem-preview-desc">{giftDescription(preview)}</p>
                  </div>
                </div>
                {preview.message && (
                  <blockquote className="mt-4 border-l-2 border-[#00E5FF] pl-4 text-sm text-[#d8d8d8] italic" data-testid="redeem-preview-message">
                    &ldquo;{preview.message}&rdquo;
                  </blockquote>
                )}
                <button
                  type="button"
                  onClick={redeem}
                  disabled={redeeming}
                  data-testid="redeem-confirm-btn"
                  className="mt-6 w-full inline-flex items-center justify-center gap-2 px-6 py-3 bg-[#f0f0f0] text-[#050505] text-xs tracking-[0.18em] uppercase font-bold border border-[#f0f0f0] hover:bg-[#FFCC00] hover:border-[#FFCC00] disabled:opacity-50 transition-colors"
                >
                  {redeeming ? "Redeeming…" : user ? "Add to my account" : "Sign in to redeem"} <ArrowRight size={14} weight="bold" />
                </button>
              </div>
            )}

            {preview && preview.status === "redeemed" && (
              <div className="mt-6 border border-[#FF3B3033] bg-[#FF3B300d] p-5 flex items-start gap-3" data-testid="redeem-already-state">
                <X size={20} weight="bold" className="text-[#FF3B30] shrink-0" />
                <div>
                  <p className="font-display tracking-tighter text-lg">Already redeemed.</p>
                  <p className="text-[#a0a0a0] text-xs mt-1">This gift was claimed on {(preview.redeemed_at || "").slice(0, 10)}. If you think this is a mistake, contact the sender.</p>
                </div>
              </div>
            )}

            {preview && preview.status === "expired" && (
              <div className="mt-6 border border-[#FF3B3033] bg-[#FF3B300d] p-5 flex items-start gap-3" data-testid="redeem-expired-state">
                <X size={20} weight="bold" className="text-[#FF3B30] shrink-0" />
                <div>
                  <p className="font-display tracking-tighter text-lg">Gift expired.</p>
                  <p className="text-[#a0a0a0] text-xs mt-1">Gift codes are valid for 5 years from purchase.</p>
                </div>
              </div>
            )}
          </div>
        )}

        {result && (
          <div className="border border-[#00E5FF] bg-[#00E5FF0d] p-8" data-testid="redeem-success-block">
            <CheckCircle size={48} weight="fill" className="text-[#00E5FF] mb-4" />
            <p className="overline text-[#a0a0a0] mb-2">// Gift received from {result.sender_name}</p>
            <h2 className="font-display font-black tracking-tighter text-3xl mb-3">You're in.</h2>
            <p className="text-[#a0a0a0] text-sm mb-2">
              <span className="text-[#f0f0f0] font-semibold">{(result.turns || 0).toLocaleString()} turns</span> have been added to your balance.
            </p>
            {result.tier_upgraded_to && (
              <p className="text-[#a0a0a0] text-sm mb-2">
                Your tier is now <span className="text-[#FFCC00] font-semibold uppercase">{result.tier_upgraded_to}</span> until {(result.tier_expires_at || "").slice(0, 10)}.
              </p>
            )}
            <Link
              to="/app/library"
              data-testid="redeem-go-cockpit-btn"
              className="mt-6 inline-flex items-center gap-2 px-6 py-3 bg-[#f0f0f0] text-[#050505] text-xs tracking-[0.18em] uppercase font-bold border border-[#f0f0f0] hover:bg-[#FFCC00] hover:border-[#FFCC00] transition-colors"
            >
              Open the cockpit <ArrowRight size={14} weight="bold" />
            </Link>
          </div>
        )}

        <p className="text-[10px] text-[#444] mt-8 tracking-widest uppercase text-center">
          New to Soliloquy? Redeeming will create your account.
        </p>
      </div>
    </div>
  );
}
