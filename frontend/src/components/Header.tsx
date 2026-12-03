"use client";

import { Dot, Icon, Logo } from "@/components/ui";
import { useAuth } from "@/hooks/useAuth";
import { useBackendConfig } from "@/hooks/useClusters";

function Pill({ children, title }: { children: React.ReactNode; title?: string }) {
  return (
    <span
      title={title}
      className="inline-flex items-center gap-2 rounded-full border border-navy-700 bg-navy-900/70 px-3 py-1 text-xs text-navy-100"
    >
      {children}
    </span>
  );
}

export function Header() {
  const { user, mode, signOut } = useAuth();
  const { data: config, isError, isLoading } = useBackendConfig();

  return (
    <header className="sticky top-0 z-20 border-b-2 border-sage-400/50 bg-navy-950 text-white">
      <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-3 px-4 py-3 sm:px-6">
        <div className="flex items-center gap-3">
          <Logo />
          <div className="leading-tight">
            <h1 className="font-semibold tracking-tight">AI Kubernetes Agent</h1>
            <p className="text-xs text-slate-400">Troubleshoot Kubernetes with AI</p>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <Pill title="FastAPI backend">
            <Dot tone={isError ? "red" : isLoading ? "slate" : "green"} pulse={isLoading} />
            {isError ? "Backend offline" : isLoading ? "Connecting…" : "Backend online"}
          </Pill>

          {config && (
            <Pill title={config.ai_enabled ? "AI reasoning through OpenRouter" : "Set OPENROUTER_API_KEY in backend/.env to enable AI"}>
              <Icon name="ai" className={`h-3.5 w-3.5 ${config.ai_enabled ? "text-sage-300" : "text-amber-300"}`} />
              {config.ai_enabled ? config.model : "Rule-based mode"}
            </Pill>
          )}

          {mode === "local" ? (
            <Pill title="No login: InsForge is not configured">Local mode</Pill>
          ) : user ? (
            <>
              <Pill>{user.email}</Pill>
              <button
                type="button"
                onClick={() => void signOut()}
                className="inline-flex items-center gap-1.5 rounded-full px-3 py-1 text-xs text-navy-200 transition hover:bg-navy-800 hover:text-white"
              >
                <Icon name="logout" className="h-3.5 w-3.5" />
                Sign out
              </button>
            </>
          ) : null}
        </div>
      </div>
    </header>
  );
}
