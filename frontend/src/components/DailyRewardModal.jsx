import React, { useEffect, useState } from "react";
import api from "../lib/api";
import { useAuth } from "../contexts/AuthContext";
import { Gift, Sparkle, Trophy, X, Copy, CheckCircle, Lightning } from "@phosphor-icons/react";
import { toast } from "sonner";


/**
 * Daily-login reward modal — pops once per UTC day for any logged-in user
 * with an unclaimed reward. Dedup'd via localStorage so a single page reload
 * inside the same day doesn't keep re-popping it.
 *
 * Mounted globally inside AppLayout. Safe to drop anywhere — it self-hides
 * when there's nothing to claim.
 */
export default function DailyRewardModal() {
  const { user } = useAuth();
  const [state, setState] = useState(null);
  const [open, setOpen] = useState(false);
  const [claiming, setClaiming] = useState(false);
  const [claimResult, setClaimResult] = useState(null);

  // Fetch the ladder + decide whether to auto-open.
  useEffect(() => {
    if (!user) return;
    // localStorage stores only a YYYY-MM-DD date string keyed by user.id —
    // used to suppress the modal across same-day page reloads. No tokens,
    // no PII; safe per XSS-storage policy. (Auth tokens live in HttpOnly
    // cookies; see /lib/api.js + sl_routers/auth.py.)
    const seenKey = `sl_rewards_seen_${user.id}`;
    let cancelled = false;
    (async () => {
      try {
        const { data } = await api.get("/account/rewards");
        if (cancelled) return;
        setState(data);
        if (data?.can_claim) {
          const lastSeen = localStorage.getItem(seenKey);
          if (lastSeen !== data.today_date) {
            setOpen(true);
            localStorage.setItem(seenKey, data.today_date);
          }
        }
      } catch { /* ignore */ }
    })();
    return () => { cancelled = true; };
  }, [user]);

  const claim = async () => {
    setClaiming(true);
    try {
      const { data } = await api.post("/account/rewards/claim");
      setClaimResult(data.claim);
      const turns = data.claim?.turns || 0;
      const coupon = data.claim?.coupon_code;
      if (coupon) {
        toast.success(`+${turns} turns + ${data.claim.coupon_pct}% off coupon`, { duration: 6000 });
      } else if (turns > 0) {
        toast.success(`+${turns} voice turns added`);
      }
      // Refresh local state so the badge updates immediately
      const r = await api.get("/account/rewards");
      setState(r.data);
    } catch (e) {
      const detail = e?.response?.data?.detail;
      toast.error(typeof detail === "string" ? detail : "Could not claim");
    } finally {
      setClaiming(false);
    }
  };

  if (!user || !open || !state) return null;

  const today = state.todays_reward;
  const day = today?.day || 0;
  const turns = today?.turns || 0;
  const couponPct = today?.coupon_pct || 0;
  const milestone = today?.milestone;
  const isMilestone = !!milestone || couponPct > 0;

  return (
    <div
      data-testid="daily-reward-backdrop"
      className="fixed inset-0 z-[110] flex items-center justify-center p-4 bg-black/85 backdrop-blur-sm"
      onClick={(e) => { if (e.target === e.currentTarget) setOpen(false); }}
    >
      <div
        data-testid="daily-reward-modal"
        className="cockpit-card max-w-lg w-full relative z-10 border-2"
        style={{ borderColor: isMilestone ? "#FFCC00" : "#00E5FF", background: "#070707" }}
      >
        <button
          onClick={() => setOpen(false)}
          data-testid="daily-reward-close"
          aria-label="Close"
          className="absolute top-3 right-3 text-[#555] hover:text-white"
        >
          <X size={16} weight="bold" />
        </button>
        <div className="p-6">
          <p className="overline inline-flex items-center gap-2 mb-2" style={{ color: isMilestone ? "#FFCC00" : "#00E5FF" }}>
            {isMilestone ? <Trophy size={12} weight="fill" /> : <Sparkle size={12} weight="fill" />}
            // Daily reward · Day {day} of 28
          </p>
          <h2 className="font-display font-black tracking-tighter text-3xl mb-3">
            {claimResult ? (
              <>You showed up.<br /><span className="text-[#a0a0a0]">Keep the streak.</span></>
            ) : milestone === "week_4" ? (
              <>28 days in a row.<br /><span className="text-[#FFCC00]">Big finale.</span></>
            ) : milestone === "week_3" ? (
              <>Week three. Locked in.</>
            ) : milestone === "week_2" ? (
              <>Two weeks. Take a discount.</>
            ) : milestone === "week_1" ? (
              <>First week clean.</>
            ) : (
              <>Welcome back, operator.</>
            )}
          </h2>

          {/* Reward visualisation */}
          {!claimResult ? (
            <div
              className="border p-4 mb-4"
              style={{ borderColor: isMilestone ? "#FFCC0055" : "#00E5FF55", background: isMilestone ? "#FFCC0008" : "#00E5FF08" }}
              data-testid="daily-reward-preview"
            >
              <div className="grid grid-cols-2 gap-4">
                <div>
                  <p className="overline text-[#555] mb-1">Voice turns</p>
                  <p className="font-display text-4xl tracking-tighter">
                    {turns > 0 ? <>+{turns}</> : "—"}
                  </p>
                </div>
                {couponPct > 0 && (
                  <div data-testid="daily-reward-coupon-preview">
                    <p className="overline text-[#FFCC00] mb-1">Discount</p>
                    <p className="font-display text-4xl tracking-tighter text-[#FFCC00]">{couponPct}% off</p>
                    <p className="text-[10px] text-[#555] uppercase tracking-wider mt-1">One-time · 30-day expiry</p>
                  </div>
                )}
              </div>
            </div>
          ) : (
            <div
              className="border p-4 mb-4"
              style={{ borderColor: "#00E5FF55", background: "#00E5FF08" }}
              data-testid="daily-reward-claimed"
            >
              <div className="flex items-start gap-3">
                <CheckCircle size={20} weight="fill" className="text-[#00E5FF] mt-1 shrink-0" />
                <div className="min-w-0">
                  <p className="font-display text-xl tracking-tighter">Claimed.</p>
                  <p className="text-sm text-[#a0a0a0] mt-1">
                    <strong className="text-white">+{claimResult.turns}</strong> voice turns added to your balance.
                  </p>
                  {claimResult.coupon_code && (
                    <div className="mt-3 border border-[#FFCC0055] bg-[#FFCC0008] p-3">
                      <p className="overline text-[#FFCC00] mb-2">// Discount code · {claimResult.coupon_pct}% off</p>
                      <div className="flex items-center gap-2 flex-wrap">
                        <code
                          data-testid="daily-reward-coupon-code"
                          className="font-display text-lg text-[#FFCC00] tracking-wider"
                        >
                          {claimResult.coupon_code}
                        </code>
                        <button
                          type="button"
                          onClick={() => {
                            try {
                              navigator.clipboard.writeText(claimResult.coupon_code);
                              toast.success("Code copied");
                            } catch { toast.info(`Code: ${claimResult.coupon_code}`); }
                          }}
                          data-testid="daily-reward-coupon-copy"
                          className="btn-secondary text-[10px] inline-flex items-center gap-1.5"
                        >
                          <Copy size={11} weight="bold" /> Copy
                        </button>
                      </div>
                      <p className="text-[10px] text-[#555] uppercase tracking-wider mt-2">
                        Paste at checkout · single use · expires in 30 days
                      </p>
                    </div>
                  )}
                </div>
              </div>
            </div>
          )}

          {/* Mini-ladder for the current week */}
          <p className="overline text-[#555] mb-2">This week&rsquo;s ladder</p>
          <div className="grid grid-cols-7 gap-1 mb-5" data-testid="daily-reward-ladder">
            {(state.ladder || []).map((r) => {
              const isToday = r.day === day && !claimResult;
              const isClaimed = state.streak_day >= r.day && !isToday;
              const accent = r.coupon_pct ? "#FFCC00" : (r.milestone ? "#FFCC00" : "#00E5FF");
              return (
                <div
                  key={r.day}
                  className="border text-center py-2 px-1"
                  style={{
                    borderColor: isToday ? accent : (isClaimed ? "#222" : "#1a1a1a"),
                    background: isToday ? `${accent}14` : (isClaimed ? "#0a0a0a" : "transparent"),
                  }}
                  data-testid={`daily-reward-ladder-day-${r.day}`}
                >
                  <p className="overline text-[#555]">D{r.day}</p>
                  <p
                    className="font-display text-sm tracking-tight"
                    style={{ color: isToday ? accent : (isClaimed ? "#555" : "#a0a0a0") }}
                  >
                    {r.coupon_pct ? `${r.coupon_pct}%` : `+${r.turns}`}
                  </p>
                </div>
              );
            })}
          </div>

          <div className="flex items-center gap-2 flex-wrap">
            {claimResult ? (
              <button
                type="button"
                onClick={() => setOpen(false)}
                data-testid="daily-reward-done"
                className="btn-primary inline-flex items-center gap-2"
              >
                <Lightning size={12} weight="fill" /> Back to the cockpit
              </button>
            ) : (
              <>
                <button
                  type="button"
                  onClick={claim}
                  disabled={claiming || !state.can_claim}
                  data-testid="daily-reward-claim-btn"
                  className="btn-primary inline-flex items-center gap-2 disabled:opacity-40"
                >
                  <Gift size={12} weight="fill" /> {claiming ? "Claiming…" : "Claim today's reward"}
                </button>
                <button
                  type="button"
                  onClick={() => setOpen(false)}
                  data-testid="daily-reward-defer"
                  className="btn-secondary text-xs"
                >
                  Later
                </button>
              </>
            )}
            <span className="overline text-[#555] ml-auto">
              Streak · Day {state.streak_day + (claimResult ? 0 : 1)} / 28
            </span>
          </div>
        </div>
      </div>
    </div>
  );
}
