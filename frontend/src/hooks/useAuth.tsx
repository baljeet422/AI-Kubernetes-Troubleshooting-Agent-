"use client";

import { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";

import { getInsforge, insforgeEnabled } from "@/services/insforge";
import type { AppUser } from "@/types";

const LOCAL_USER: AppUser = { id: "local-user", email: "local mode", name: "Local user" };

interface SignUpResult {
  needsVerification: boolean;
  method?: "code" | "link";
}

interface AuthContextValue {
  user: AppUser | null;
  loading: boolean;
  mode: "insforge" | "local";
  signIn: (email: string, password: string) => Promise<void>;
  signUp: (email: string, password: string, name: string) => Promise<SignUpResult>;
  verifyEmail: (email: string, otp: string) => Promise<void>;
  signOut: () => Promise<void>;
}

const AuthContext = createContext<AuthContextValue | null>(null);

function toAppUser(user: { id: string; email: string; profile?: { name?: string | null } | null } | null): AppUser | null {
  if (!user) return null;
  return { id: user.id, email: user.email, name: user.profile?.name ?? undefined };
}

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [user, setUser] = useState<AppUser | null>(insforgeEnabled ? null : LOCAL_USER);
  const [loading, setLoading] = useState(insforgeEnabled);

  useEffect(() => {
    const insforge = getInsforge();
    if (!insforge) return;
    let cancelled = false;
    // Rehydrate the session (the SDK uses the httpOnly refresh cookie)
    insforge.auth.getCurrentUser().then(({ data }) => {
      if (cancelled) return;
      setUser(toAppUser(data?.user ?? null));
      setLoading(false);
    });
    return () => {
      cancelled = true;
    };
  }, []);

  const signIn = useCallback(async (email: string, password: string) => {
    const insforge = getInsforge();
    if (!insforge) return;
    const { data, error } = await insforge.auth.signInWithPassword({ email, password });
    if (error) {
      if (error.statusCode === 403) throw new Error("Please verify your email before signing in.");
      throw new Error(error.message || "Sign in failed");
    }
    setUser(toAppUser(data?.user ?? null));
  }, []);

  const signUp = useCallback(async (email: string, password: string, name: string): Promise<SignUpResult> => {
    const insforge = getInsforge();
    if (!insforge) return { needsVerification: false };
    const { data, error } = await insforge.auth.signUp({
      email,
      password,
      name,
      redirectTo: `${window.location.origin}/login`,
    });
    if (error) throw new Error(error.message || "Sign up failed");
    if (data?.requireEmailVerification) {
      const { data: config } = await insforge.auth.getPublicAuthConfig();
      return { needsVerification: true, method: config?.verifyEmailMethod ?? "code" };
    }
    if (data?.accessToken) setUser(toAppUser(data.user ?? null));
    return { needsVerification: false };
  }, []);

  const verifyEmail = useCallback(async (email: string, otp: string) => {
    const insforge = getInsforge();
    if (!insforge) return;
    const { data, error } = await insforge.auth.verifyEmail({ email, otp });
    if (error) throw new Error(error.message || "Invalid or expired code");
    setUser(toAppUser(data?.user ?? null));
  }, []);

  const signOut = useCallback(async () => {
    const insforge = getInsforge();
    if (!insforge) return;
    await insforge.auth.signOut();
    setUser(null);
  }, []);

  const value = useMemo<AuthContextValue>(
    () => ({
      user,
      loading,
      mode: insforgeEnabled ? "insforge" : "local",
      signIn,
      signUp,
      verifyEmail,
      signOut,
    }),
    [user, loading, signIn, signUp, verifyEmail, signOut],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used inside <AuthProvider>");
  return ctx;
}
