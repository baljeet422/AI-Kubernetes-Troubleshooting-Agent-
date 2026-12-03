"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";

import { Logo } from "@/components/ui";
import { useAuth } from "@/hooks/useAuth";

type Mode = "signin" | "signup" | "verify" | "check-email";

export function LoginForm() {
  const router = useRouter();
  const { user, loading, mode: authMode, signIn, signUp, verifyEmail } = useAuth();
  const [mode, setMode] = useState<Mode>("signin");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [name, setName] = useState("");
  const [otp, setOtp] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  // Already signed in (or local mode) -> dashboard
  useEffect(() => {
    if (authMode === "local" || (!loading && user)) router.replace("/");
  }, [authMode, loading, user, router]);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setBusy(true);
    try {
      if (mode === "signin") {
        await signIn(email, password);
      } else if (mode === "signup") {
        const res = await signUp(email, password, name);
        if (res.needsVerification) setMode(res.method === "link" ? "check-email" : "verify");
      } else if (mode === "verify") {
        await verifyEmail(email, otp);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Authentication failed");
    } finally {
      setBusy(false);
    }
  };

  const input = "w-full rounded-md border border-navy-200 px-3 py-2 text-sm focus:border-sage-500 focus:outline-none";

  return (
    <main className="relative flex flex-1 items-center justify-center overflow-hidden bg-linear-to-br from-navy-950 via-navy-900 to-navy-800 px-6 py-16">
      <div className="pointer-events-none absolute -top-24 -left-24 h-96 w-96 rounded-full bg-sage-300/15 blur-3xl" aria-hidden="true" />
      <div className="pointer-events-none absolute -right-24 -bottom-24 h-96 w-96 rounded-full bg-sage-400/10 blur-3xl" aria-hidden="true" />
      <div className="relative w-full max-w-sm rounded-2xl border-t-4 border-sage-300 bg-white p-8 shadow-2xl ring-1 ring-navy-900/10">
        <div className="mb-6 flex flex-col items-center text-center">
          <div className="mb-3"><Logo size="lg" /></div>
          <h1 className="text-xl font-semibold text-navy-900">AI Kubernetes Agent</h1>
          <p className="text-sm text-slate-500">
            {mode === "signup" ? "Create an account" : mode === "verify" ? "Verify your email" : "Sign in to investigate clusters"}
          </p>
        </div>

        {mode === "check-email" ? (
          <div className="space-y-4 text-center text-sm text-slate-600">
            <p>We sent a verification link to <b>{email}</b>. Click it, then sign in.</p>
            <button onClick={() => setMode("signin")} className="text-navy-600 hover:underline">Back to sign in</button>
          </div>
        ) : (
          <form onSubmit={submit} className="space-y-3">
            {mode === "signup" && (
              <input className={input} placeholder="Name" value={name} onChange={(e) => setName(e.target.value)} />
            )}
            {mode !== "verify" && (
              <>
                <input className={input} type="email" required placeholder="Email" autoComplete="email"
                  value={email} onChange={(e) => setEmail(e.target.value)} />
                <input className={input} type="password" required minLength={6} placeholder="Password"
                  autoComplete={mode === "signup" ? "new-password" : "current-password"}
                  value={password} onChange={(e) => setPassword(e.target.value)} />
              </>
            )}
            {mode === "verify" && (
              <>
                <p className="text-sm text-slate-600">Enter the 6-digit code sent to <b>{email}</b>.</p>
                <input className={input} inputMode="numeric" maxLength={6} required placeholder="123456"
                  value={otp} onChange={(e) => setOtp(e.target.value)} />
              </>
            )}

            {error && <p className="rounded-md bg-red-50 p-2 text-sm text-red-700">{error}</p>}

            <button type="submit" disabled={busy}
              className="w-full rounded-md bg-navy-800 py-2 text-sm font-semibold text-white hover:bg-navy-900 disabled:opacity-50">
              {busy ? "Please wait..." : mode === "signup" ? "Create account" : mode === "verify" ? "Verify" : "Sign in"}
            </button>

            {mode !== "verify" && (
              <p className="text-center text-sm text-slate-500">
                {mode === "signin" ? "No account? " : "Already have an account? "}
                <button type="button" onClick={() => { setMode(mode === "signin" ? "signup" : "signin"); setError(null); }}
                  className="text-navy-600 hover:underline">
                  {mode === "signin" ? "Sign up" : "Sign in"}
                </button>
              </p>
            )}
          </form>
        )}
      </div>
    </main>
  );
}
