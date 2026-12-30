import React, { Suspense, lazy } from "react";
import { BrowserRouter, Routes, Route, Navigate } from "react-router-dom";
import "./App.css";
import { AuthProvider, useAuth } from "./contexts/AuthContext";
import { Toaster } from "sonner";
import Landing from "./pages/Landing";
import Auth from "./pages/Auth";
import AppLayout from "./pages/AppLayout";
import PersonaPublic from "./pages/PersonaPublic";
import ForgotPassword from "./pages/ForgotPassword";
import Marketplace from "./pages/Marketplace";
import Try from "./pages/Try";
import VerifyEmail from "./pages/VerifyEmail";
import Redeem from "./pages/Redeem";
import PrivacyPolicy from "./pages/legal/PrivacyPolicy";
import TermsOfService from "./pages/legal/TermsOfService";
import CookiePolicy from "./pages/legal/CookiePolicy";
import AIDisclaimer from "./pages/legal/AIDisclaimer";

// Heavy authed pages are code-split. Each lazy import lands as its own JS
// chunk so opening /app doesn't ship Sandbox+PersonaEditor+Admin all at once,
// and switching sessions no longer freezes the current view while the next
// chunk loads — the Suspense fallback below shows an instant skeleton.
const Library = lazy(() => import("./pages/Library"));
const PersonaEditor = lazy(() => import("./pages/PersonaEditor"));
const Sandbox = lazy(() => import("./pages/Sandbox"));
const Sessions = lazy(() => import("./pages/Sessions"));
const Settings = lazy(() => import("./pages/Settings"));
const Reels = lazy(() => import("./pages/Reels"));
const Admin = lazy(() => import("./pages/Admin"));
const GiftPage = lazy(() => import("./pages/Gift"));


function RouteSkeleton() {
  // Instant-render placeholder that matches the cockpit aesthetic. Rendered
  // by Suspense while any lazy() route chunk downloads. Keeping this
  // deliberately minimal so it never adds perceived lag on cache-hit routes.
  return (
    <div
      data-testid="route-skeleton"
      className="min-h-[60vh] flex items-center justify-center text-[#555] font-mono text-[11px] tracking-[0.16em] uppercase animate-pulse"
    >
      // loading channel…
    </div>
  );
}

function Protected({ children }) {
  const { user, loading } = useAuth();
  if (loading) {
    return (
      <div className="min-h-screen flex items-center justify-center text-[#555] font-mono overline">
        Booting cockpit…
      </div>
    );
  }
  if (!user) return <Navigate to="/auth" replace />;
  return children;
}

export default function App() {
  return (
    <AuthProvider>
      <BrowserRouter>
        <Toaster
          theme="dark"
          position="top-right"
          toastOptions={{
            style: {
              background: "#0a0a0a",
              border: "1px solid #222",
              borderRadius: 0,
              fontFamily: "JetBrains Mono, monospace",
              color: "#f0f0f0",
            },
          }}
        />
        <Routes>
          <Route path="/" element={<Landing />} />
          <Route path="/auth" element={<Auth />} />
          <Route path="/forgot" element={<ForgotPassword />} />
          <Route path="/discover" element={<Marketplace />} />
          <Route path="/try" element={<Try />} />
          <Route path="/p/:id" element={<PersonaPublic />} />
          <Route path="/verify-email" element={<VerifyEmail />} />
          <Route path="/redeem" element={<Redeem />} />
          <Route path="/legal/privacy" element={<PrivacyPolicy />} />
          <Route path="/legal/terms" element={<TermsOfService />} />
          <Route path="/legal/cookies" element={<CookiePolicy />} />
          <Route path="/legal/ai-disclaimer" element={<AIDisclaimer />} />
          <Route
            path="/app"
            element={
              <Protected>
                <AppLayout />
              </Protected>
            }
          >
            <Route index element={<Navigate to="library" replace />} />
            <Route
              path="library"
              element={
                <Suspense fallback={<RouteSkeleton />}>
                  <Library />
                </Suspense>
              }
            />
            <Route
              path="persona/new"
              element={
                <Suspense fallback={<RouteSkeleton />}>
                  <PersonaEditor />
                </Suspense>
              }
            />
            <Route
              path="persona/:id/edit"
              element={
                <Suspense fallback={<RouteSkeleton />}>
                  <PersonaEditor />
                </Suspense>
              }
            />
            <Route
              path="sandbox/:sessionId"
              element={
                <Suspense fallback={<RouteSkeleton />}>
                  <Sandbox />
                </Suspense>
              }
            />
            <Route
              path="sessions"
              element={
                <Suspense fallback={<RouteSkeleton />}>
                  <Sessions />
                </Suspense>
              }
            />
            <Route
              path="reels"
              element={
                <Suspense fallback={<RouteSkeleton />}>
                  <Reels />
                </Suspense>
              }
            />
            <Route
              path="gift"
              element={
                <Suspense fallback={<RouteSkeleton />}>
                  <GiftPage />
                </Suspense>
              }
            />
            <Route
              path="gift/success"
              element={
                <Suspense fallback={<RouteSkeleton />}>
                  <GiftPage />
                </Suspense>
              }
            />
            <Route
              path="settings"
              element={
                <Suspense fallback={<RouteSkeleton />}>
                  <Settings />
                </Suspense>
              }
            />
            <Route
              path="admin"
              element={
                <Suspense fallback={<RouteSkeleton />}>
                  <Admin />
                </Suspense>
              }
            />
          </Route>
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </BrowserRouter>
    </AuthProvider>
  );
}
