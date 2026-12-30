import React from "react";
import { NavLink, Outlet, useNavigate } from "react-router-dom";
import { useAuth } from "../contexts/AuthContext";
import { Books, ClockCounterClockwise, Gear, SignOut, Plus, MusicNotes, Microphone, Storefront, EnvelopeSimple, X, ShieldCheck, Gift } from "@phosphor-icons/react";
import { toast } from "sonner";
import api from "../lib/api";
import WelcomeModal from "../components/WelcomeModal";
import SpamWarningModal from "../components/SpamWarningModal";
import RoyceWarningModal from "../components/RoyceWarningModal";
import DailyRewardModal from "../components/DailyRewardModal";

function VerifyEmailBanner({ user, onResend }) {
  const [busy, setBusy] = React.useState(false);
  const [dismissed, setDismissed] = React.useState(false);
  if (!user || user.email_verified || dismissed) return null;
  return (
    <div
      data-testid="verify-email-banner"
      className="border-b border-[#FFCC0044] bg-[#FFCC000d] px-6 py-3 flex items-center gap-3 flex-wrap"
    >
      <EnvelopeSimple size={14} weight="duotone" className="text-[#FFCC00] shrink-0" />
      <p className="text-[#f0f0f0] text-xs leading-snug flex-1 min-w-[200px]">
        <span className="text-[#FFCC00] overline mr-2">// Verify your email</span>
        We sent a link to <strong>{user.email}</strong>. Check your inbox &mdash; or your spam folder.
      </p>
      <button
        type="button"
        onClick={async () => {
          setBusy(true);
          await onResend();
          setBusy(false);
        }}
        disabled={busy}
        data-testid="verify-email-banner-resend"
        className="overline text-[#00E5FF] hover:text-white px-2 py-1 border border-[#00E5FF44] hover:border-[#00E5FF]"
      >
        {busy ? "Sending…" : "Resend"}
      </button>
      <button
        type="button"
        onClick={() => setDismissed(true)}
        data-testid="verify-email-banner-dismiss"
        aria-label="Dismiss"
        className="text-[#555] hover:text-white"
      >
        <X size={14} weight="bold" />
      </button>
    </div>
  );
}

export default function AppLayout() {
  const { user, logout } = useAuth();
  const navigate = useNavigate();

  const resendVerification = async () => {
    try {
      const { data } = await api.post("/auth/resend-verification");
      if (data?.already_verified) {
        toast.success("You're already verified.");
      } else if (data?.ok) {
        toast.success("Verification email re-sent.");
      } else {
        toast.error(data?.message || "Couldn't resend right now.");
      }
    } catch (e) {
      const detail = e?.response?.data?.detail;
      toast.error(typeof detail === "string" ? detail : "Couldn't resend right now.");
    }
  };

  const navItems = [
    { to: "/app/library", label: "Library", icon: <Books size={18} weight="duotone" />, testid: "nav-library" },
    // "Sandbox" is a smart-jump: take the operator to their most recent open
    // session, or land on the library to pick a persona if none exist yet.
    {
      kind: "action",
      onClick: async () => {
        try {
          const { data } = await api.get("/sessions");
          if (Array.isArray(data) && data.length > 0) {
            navigate(`/app/sandbox/${data[0].id}`);
            return;
          }
        } catch { /* swallow — fall through to library */ }
        toast("Pick a persona to enter the sandbox.", { description: "We'll spin up a fresh session from the Library." });
        navigate("/app/library");
      },
      label: "Sandbox",
      icon: <Microphone size={18} weight="duotone" />,
      testid: "nav-sandbox",
    },
    { to: "/discover", label: "Marketplace", icon: <Storefront size={18} weight="duotone" />, testid: "nav-marketplace" },
    { to: "/app/sessions", label: "Sessions", icon: <ClockCounterClockwise size={18} weight="duotone" />, testid: "nav-sessions" },
    { to: "/app/reels", label: "Reels", icon: <MusicNotes size={18} weight="duotone" />, testid: "nav-reels" },
    { to: "/app/gift", label: "Gift", icon: <Gift size={18} weight="duotone" />, testid: "nav-gift" },
    { to: "/redeem", label: "Redeem code", icon: <Gift size={18} weight="fill" />, testid: "nav-redeem" },
    { to: "/app/settings", label: "Settings", icon: <Gear size={18} weight="duotone" />, testid: "nav-settings" },
  ];

  // Admin-only sidebar entry. Visible only when the authed user has been
  // granted admin or superadmin role. Renders below the standard items.
  const adminNav = (user?.role === "admin" || user?.role === "superadmin")
    ? { to: "/app/admin", label: "Admin", icon: <ShieldCheck size={18} weight="duotone" />, testid: "nav-admin" }
    : null;

  return (
    <div className="min-h-screen bg-[#050505] text-[#f0f0f0] grid grid-cols-1 md:grid-cols-[260px_1fr] relative-z">
      <aside className="border-r border-[#222] flex flex-col" data-testid="app-sidebar">
        <div className="px-4 py-6 border-b border-[#222] flex items-center justify-center">
          <img src="/logo-full.png" alt="Soliloquy" className="h-20 w-auto" />
        </div>

        <div className="px-6 py-5 border-b border-[#222] flex items-center gap-3">
          {user?.avatar_url ? (
            <img src={user.avatar_url} alt="" className="w-10 h-10 object-cover border border-[#222] shrink-0" data-testid="sidebar-avatar" />
          ) : (
            <div className="w-10 h-10 border border-[#222] bg-[#0a0a0a] shrink-0" />
          )}
          <div className="min-w-0">
            <p className="overline text-[#555] mb-1">Operator</p>
            <p className="font-display text-lg tracking-tight truncate" data-testid="sidebar-username">
              {user?.display_name || "—"}
            </p>
            <p className="text-[#555] text-xs truncate">{user?.email}</p>
          </div>
        </div>

        <button
          data-testid="sidebar-new-persona-btn"
          onClick={() => navigate("/app/persona/new")}
          className="m-4 btn-primary inline-flex items-center justify-center gap-2"
        >
          <Plus size={14} weight="bold" /> New persona
        </button>

        <nav className="flex-1 flex flex-col gap-1 px-2 mt-2">
          {navItems.map((n) =>
            n.kind === "action" ? (
              <button
                key={n.label}
                type="button"
                onClick={n.onClick}
                data-testid={n.testid}
                className="text-left flex items-center gap-3 px-4 py-3 overline transition-colors text-[#a0a0a0] hover:bg-[#0a0a0a]"
              >
                {n.icon}
                <span>{n.label}</span>
              </button>
            ) : (
              <NavLink
                key={n.to}
                to={n.to}
                data-testid={n.testid}
                end={n.to === "/discover"}
                className={({ isActive }) =>
                  `flex items-center gap-3 px-4 py-3 overline transition-colors ${
                    isActive ? "bg-[#141414] text-white border-l-2 border-[#00E5FF]" : "text-[#a0a0a0] hover:bg-[#0a0a0a]"
                  }`
                }
              >
                {n.icon}
                <span>{n.label}</span>
              </NavLink>
            ),
          )}
          {adminNav && (
            <NavLink
              to={adminNav.to}
              data-testid={adminNav.testid}
              className={({ isActive }) =>
                `mt-2 flex items-center gap-3 px-4 py-3 overline transition-colors border-t border-[#1a1a1a] pt-4 ${
                  isActive ? "bg-[#141414] text-white border-l-2 border-[#FFCC00]" : "text-[#FFCC00] hover:bg-[#0a0a0a]"
                }`
              }
            >
              {adminNav.icon}
              <span>{adminNav.label}</span>
            </NavLink>
          )}
        </nav>

        <button
          data-testid="sidebar-logout-btn"
          onClick={() => {
            logout();
            navigate("/");
          }}
          className="m-4 btn-secondary inline-flex items-center justify-center gap-2"
        >
          <SignOut size={14} weight="bold" /> Sign out
        </button>
      </aside>

      <main className="min-w-0">
        <VerifyEmailBanner user={user} onResend={resendVerification} />
        <Outlet />
      </main>
      <WelcomeModal />
      <SpamWarningModal />
      <RoyceWarningModal />
      <DailyRewardModal />
    </div>
  );
}
