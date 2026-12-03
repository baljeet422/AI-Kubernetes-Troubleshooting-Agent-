"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState, type FormEvent } from "react";

import { ErrorAlert } from "@/components/ErrorAlert";
import { Dot, Icon, Spinner, type Tone } from "@/components/ui";
import { useProviders } from "@/hooks/useClusters";
import { addCluster, toApiError } from "@/services/api";
import type { AddClusterResult, ApiError, ClusterProvider, ProviderField } from "@/types";

type Values = Record<string, string | boolean>;

const MAX_UPLOAD_BYTES = 512_000;

function defaultsFor(provider: ClusterProvider): Values {
  const values: Values = {};
  for (const f of provider.fields) {
    values[f.name] = f.type === "checkbox" ? Boolean(f.default) : typeof f.default === "string" ? f.default : "";
  }
  return values;
}

/** The command the backend will run, with what the user typed filled in. Secrets never appear here. */
function previewCommand(provider: ClusterProvider, values: Values): string {
  if (!provider.command_template) return "";
  let template = provider.command_template;
  const location = values.location;
  if (provider.id === "gke" && typeof location === "string" && location.split("-").length === 3) {
    template = template.replace("--region", "--zone");
  }
  return template.replace(/\{(\w+)\}/g, (_, key: string) => {
    const v = values[key];
    return typeof v === "string" && v.trim() ? v.trim() : `‹${key}›`;
  });
}

const inputClass =
  "w-full rounded-lg border border-navy-200 bg-white px-3 text-sm text-navy-900 shadow-sm placeholder:text-slate-400 focus:border-sage-500 focus:ring-2 focus:ring-sage-400/30 focus:outline-none";

function FieldInput({ field, value, onChange }: { field: ProviderField; value: string | boolean; onChange: (v: string | boolean) => void }) {
  const id = `add-cluster-${field.name}`;
  const [uploadNote, setUploadNote] = useState<string | null>(null);

  if (field.type === "checkbox") {
    return (
      <div>
        <label htmlFor={id} className="flex items-start gap-2.5 text-sm text-navy-700">
          <input
            id={id}
            type="checkbox"
            checked={Boolean(value)}
            onChange={(e) => onChange(e.target.checked)}
            className="mt-0.5 h-4 w-4 rounded border-navy-200 text-navy-600 focus:ring-sage-500"
          />
          <span>
            {field.label}
            {field.help && <span className="block text-xs text-slate-500">{field.help}</span>}
          </span>
        </label>
      </div>
    );
  }

  return (
    <div>
      <div className="mb-1 flex items-center justify-between gap-2">
        <label htmlFor={id} className="text-sm font-medium text-navy-800">
          {field.label}
          {!field.required && <span className="ml-1 text-xs font-normal text-slate-400">(optional)</span>}
        </label>
        {field.allow_upload && (
          <label className="inline-flex cursor-pointer items-center gap-1 rounded-md px-2 py-1 text-xs font-medium text-navy-700 hover:bg-sage-50">
            <Icon name="upload" className="h-3.5 w-3.5" />
            Upload file
            <input
              type="file"
              className="sr-only"
              onChange={async (e) => {
                const file = e.target.files?.[0];
                e.target.value = "";
                if (!file) return;
                if (file.size > MAX_UPLOAD_BYTES) {
                  setUploadNote("That file is too large (max 500 KB).");
                  return;
                }
                setUploadNote(null);
                onChange(await file.text());
              }}
            />
          </label>
        )}
      </div>
      {field.type === "textarea" ? (
        <textarea
          id={id}
          value={String(value ?? "")}
          onChange={(e) => onChange(e.target.value)}
          placeholder={field.placeholder}
          rows={6}
          spellCheck={false}
          autoComplete="off"
          className={`${inputClass} py-2 font-mono text-xs leading-relaxed`}
        />
      ) : (
        <input
          id={id}
          type={field.type === "password" ? "password" : "text"}
          value={String(value ?? "")}
          onChange={(e) => onChange(e.target.value)}
          placeholder={field.placeholder}
          spellCheck={false}
          autoComplete="off"
          className={`${inputClass} h-10`}
        />
      )}
      {uploadNote && <p className="mt-1 text-xs text-red-600">{uploadNote}</p>}
      {field.help && <p className="mt-1 text-xs text-slate-500">{field.help}</p>}
    </div>
  );
}

const STATUS_TONE: Record<string, { tone: Tone; text: string }> = {
  reachable: { tone: "green", text: "Reachable" },
  unreachable: { tone: "red", text: "Not reachable yet" },
  unauthorized: { tone: "amber", text: "Credentials rejected" },
};

interface Props {
  onClose: () => void;
  /** Called with the first added cluster's name when the dialog closes after a successful add. */
  onAdded: (contextName: string) => void;
}

export function AddClusterDialog({ onClose, onAdded }: Props) {
  const dialogRef = useRef<HTMLDialogElement>(null);
  const queryClient = useQueryClient();
  const providers = useProviders();

  const [providerId, setProviderId] = useState("");
  const [values, setValues] = useState<Values>({});
  const [displayName, setDisplayName] = useState("");
  const [replace, setReplace] = useState(false);
  const [phase, setPhase] = useState<"form" | "submitting" | "done">("form");
  const [error, setError] = useState<ApiError | null>(null);
  const [result, setResult] = useState<AddClusterResult | null>(null);

  useEffect(() => {
    const dialog = dialogRef.current;
    if (dialog && !dialog.open) dialog.showModal();
  }, []);

  const list = providers.data?.providers ?? [];
  const provider = list.find((p) => p.id === providerId) ?? null;
  const groups = Array.from(new Set(list.map((p) => p.group)));
  const managementDisabled = providers.data?.management_enabled === false;

  const missing = provider
    ? provider.fields.filter((f) => f.required && f.type !== "checkbox" && !String(values[f.name] ?? "").trim())
    : [];
  const cliMissing = !!provider && !provider.cli_available;
  const canSubmit = !!provider && missing.length === 0 && !cliMissing && phase === "form";
  const command = provider ? previewCommand(provider, values) : "";
  const showReplace = replace || error?.code === "context_exists";

  function chooseProvider(id: string) {
    const next = list.find((p) => p.id === id);
    setProviderId(id);
    setValues(next ? defaultsFor(next) : {});
    setDisplayName("");
    setReplace(false);
    setError(null);
  }

  async function submit(e: FormEvent) {
    e.preventDefault();
    if (!provider || !canSubmit) return;
    setPhase("submitting");
    setError(null);
    try {
      const res = await addCluster({
        provider: provider.id,
        values,
        context_name: provider.asks_display_name ? displayName.trim() || null : null,
        replace_existing: replace,
      });
      setResult(res);
      setPhase("done");
      void queryClient.invalidateQueries({ queryKey: ["clusters"] });
    } catch (err) {
      setError(toApiError(err));
      setPhase("form");
    }
  }

  function addAnother() {
    setResult(null);
    setPhase("form");
    setProviderId("");
    setValues({});
    setDisplayName("");
    setReplace(false);
    setError(null);
  }

  function handleClosed() {
    const first = result?.added[0]?.name;
    if (first) onAdded(first);
    onClose();
  }

  return (
    <dialog
      ref={dialogRef}
      onClose={handleClosed}
      onClick={(e) => {
        if (e.target === e.currentTarget) e.currentTarget.close(); // click on the backdrop
      }}
      aria-labelledby="add-cluster-title"
      className="m-auto max-h-[calc(100dvh-2rem)] w-[calc(100%-2rem)] max-w-2xl overflow-hidden rounded-2xl bg-white p-0 text-navy-900 shadow-2xl backdrop:bg-navy-950/60 backdrop:backdrop-blur-sm open:flex open:flex-col"
    >
      <div className="flex shrink-0 items-start justify-between gap-4 border-b border-navy-100 px-6 py-4">
        <div>
          <h2 id="add-cluster-title" className="text-lg font-semibold tracking-tight">
            Add a cluster
          </h2>
          <p className="text-sm text-slate-500">Tell the agent where your cluster is. It sets up the connection for you.</p>
        </div>
        <button
          type="button"
          aria-label="Close"
          onClick={() => dialogRef.current?.close()}
          className="rounded-md p-1.5 text-slate-500 hover:bg-sage-100 hover:text-navy-900"
        >
          <Icon name="x" className="h-5 w-5" />
        </button>
      </div>

      {phase === "done" && result ? (
        <div className="min-h-0 flex-1 space-y-4 overflow-y-auto px-6 py-5">
          <div className="flex gap-3 rounded-xl border border-sage-200 bg-sage-50 p-4">
            <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-sage-500 text-white">
              <Icon name="check" className="h-5 w-5" />
            </span>
            <div>
              <p className="font-semibold text-sage-900">{result.message}</p>
              <p className="text-sm text-sage-800">It is now in your cluster list and ready to investigate.</p>
            </div>
          </div>

          <ul className="space-y-2">
            {result.added.map((c) => {
              const s = STATUS_TONE[c.status] ?? STATUS_TONE.unreachable;
              return (
                <li key={c.name} className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-navy-100 px-3 py-2.5">
                  <span className="flex min-w-0 items-center gap-2">
                    <Icon name="server" className="h-4 w-4 shrink-0 text-slate-400" />
                    <span className="truncate font-medium text-navy-900">{c.name}</span>
                  </span>
                  <span className="flex items-center gap-1.5 text-xs text-slate-600">
                    <Dot tone={s.tone} />
                    {s.text}
                    {c.server_version && <span className="text-slate-400">· {c.server_version}</span>}
                  </span>
                </li>
              );
            })}
          </ul>

          {result.warnings.length > 0 && (
            <div className="space-y-1 rounded-lg border border-amber-200 bg-amber-50 p-3 text-xs text-amber-900">
              {result.warnings.map((w) => (
                <p key={w} className="flex gap-2">
                  <Icon name="alert" className="mt-px h-4 w-4 shrink-0 text-amber-600" />
                  <span>{w}</span>
                </p>
              ))}
            </div>
          )}

          {result.command && (
            <div>
              <p className="mb-1 text-xs font-semibold tracking-wide text-slate-500 uppercase">Command that was run</p>
              <code className="block rounded-lg bg-navy-950 px-3 py-2 font-mono text-xs break-all text-sage-300">$ {result.command}</code>
            </div>
          )}
          <p className="text-xs text-slate-500">
            Saved to <span className="font-mono">{result.kubeconfig}</span>
            {result.backup ? <> · previous version kept as <span className="font-mono">{result.backup}</span></> : null}
          </p>
        </div>
      ) : (
        <form onSubmit={submit} className="flex min-h-0 flex-1 flex-col">
          <div className="min-h-0 flex-1 space-y-5 overflow-y-auto px-6 py-5">
            {providers.isLoading && (
              <p className="flex items-center gap-2 text-sm text-slate-500">
                <Spinner /> Loading options…
              </p>
            )}
            {providers.isError && <ErrorAlert error={toApiError(providers.error)} compact />}
            {managementDisabled && (
              <ErrorAlert
                compact
                error={{
                  code: "cluster_management_disabled",
                  title: "Adding clusters is turned off",
                  message: "This server does not allow adding clusters from the dashboard.",
                  hints: ["Set ALLOW_CLUSTER_MANAGEMENT=true in backend/.env and restart the backend"],
                }}
              />
            )}

            {providers.data && !managementDisabled && (
              <>
                <div>
                  <label htmlFor="add-cluster-provider" className="mb-1 block text-sm font-medium text-navy-800">
                    Where is your cluster?
                  </label>
                  <select
                    id="add-cluster-provider"
                    value={providerId}
                    onChange={(e) => chooseProvider(e.target.value)}
                    className={`${inputClass} h-10`}
                  >
                    <option value="">Choose a location…</option>
                    {groups.map((g) => (
                      <optgroup key={g} label={g}>
                        {list
                          .filter((p) => p.group === g)
                          .map((p) => (
                            <option key={p.id} value={p.id}>
                              {p.label}
                            </option>
                          ))}
                      </optgroup>
                    ))}
                  </select>
                  {provider && <p className="mt-1.5 text-sm text-slate-600">{provider.description}</p>}
                  {!provider && (
                    <p className="mt-1.5 text-xs text-slate-500">
                      Minikube and Docker Desktop add themselves to your kubeconfig. Just refresh the cluster list.
                    </p>
                  )}
                </div>

                {cliMissing && provider && (
                  <div className="flex gap-2 rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900">
                    <Icon name="alert" className="mt-0.5 h-4 w-4 shrink-0 text-amber-600" />
                    <div>
                      <p className="font-medium">The &lsquo;{provider.requires_cli}&rsquo; command was not found on the backend machine.</p>
                      <p className="mt-0.5 text-xs">{provider.install_hint}</p>
                      <p className="mt-0.5 text-xs">Then restart the backend and reopen this window.</p>
                    </div>
                  </div>
                )}

                {provider && (
                  <>
                    {provider.fields.map((f) => (
                      <FieldInput
                        key={f.name}
                        field={f}
                        value={values[f.name] ?? (f.type === "checkbox" ? false : "")}
                        onChange={(v) => setValues((prev) => ({ ...prev, [f.name]: v }))}
                      />
                    ))}

                    {provider.asks_display_name && (
                      <div>
                        <label htmlFor="add-cluster-display-name" className="mb-1 block text-sm font-medium text-navy-800">
                          Display name <span className="text-xs font-normal text-slate-400">(optional)</span>
                        </label>
                        <input
                          id="add-cluster-display-name"
                          value={displayName}
                          onChange={(e) => setDisplayName(e.target.value)}
                          placeholder="e.g. production"
                          autoComplete="off"
                          className={`${inputClass} h-10`}
                        />
                        <p className="mt-1 text-xs text-slate-500">How the cluster is named in the list. Leave empty for a sensible default.</p>
                      </div>
                    )}

                    <div className="rounded-lg border border-navy-100 bg-sage-50 p-3">
                      <p className="mb-1.5 text-xs font-semibold tracking-wide text-slate-500 uppercase">What will happen</p>
                      {command ? (
                        <>
                          <p className="mb-1.5 text-xs text-slate-600">The backend runs this command, then adds the result to your kubeconfig:</p>
                          <code className="block rounded-md bg-navy-950 px-3 py-2 font-mono text-xs break-all text-sage-300">$ {command}</code>
                        </>
                      ) : (
                        <p className="text-xs text-slate-600">No external command is run. The details are checked and added to your kubeconfig.</p>
                      )}
                      <p className="mt-2 text-xs text-slate-500">
                        Your kubeconfig <span className="font-mono">{providers.data.kubeconfig_target}</span> is backed up before any change.
                      </p>
                    </div>
                  </>
                )}

              </>
            )}
          </div>

          {/* Outside the scrolling area so a failure is always visible next to the button */}
          {(error || showReplace) && (
            <div className="max-h-56 shrink-0 space-y-3 overflow-y-auto border-t border-navy-100 px-6 py-3">
              {error && <ErrorAlert error={error} compact />}
              {showReplace && (
                <label className="flex items-start gap-2.5 rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900">
                  <input
                    type="checkbox"
                    checked={replace}
                    onChange={(e) => setReplace(e.target.checked)}
                    className="mt-0.5 h-4 w-4 rounded border-amber-400 text-navy-600"
                  />
                  <span>
                    Replace the existing entry
                    <span className="block text-xs text-amber-800">Use this to refresh credentials for a cluster that is already listed.</span>
                  </span>
                </label>
              )}
            </div>
          )}

          <div className="flex shrink-0 flex-wrap items-center justify-between gap-3 border-t border-navy-100 bg-sage-50 px-6 py-3">
            <p className="text-xs text-slate-500">
              {phase === "submitting" ? "Working… cloud logins can take up to a minute." : "Secrets stay on the backend machine and are never shown again."}
            </p>
            <div className="flex gap-2">
              <button
                type="button"
                onClick={() => dialogRef.current?.close()}
                className="h-10 rounded-lg border border-navy-200 bg-white px-4 text-sm font-medium text-navy-700 hover:bg-sage-50"
              >
                Cancel
              </button>
              <button
                type="submit"
                disabled={!canSubmit}
                className="inline-flex h-10 items-center gap-2 rounded-lg bg-navy-800 px-5 text-sm font-semibold text-white shadow-sm hover:bg-navy-900 disabled:cursor-not-allowed disabled:opacity-50"
              >
                {phase === "submitting" ? <Spinner /> : <Icon name="plus" className="h-4 w-4" />}
                {phase === "submitting" ? "Adding…" : "Add cluster"}
              </button>
            </div>
          </div>
        </form>
      )}

      {phase === "done" && (
        <div className="flex shrink-0 justify-end gap-2 border-t border-navy-100 bg-sage-50 px-6 py-3">
          <button
            type="button"
            onClick={addAnother}
            className="h-10 rounded-lg border border-navy-200 bg-white px-4 text-sm font-medium text-navy-700 hover:bg-sage-50"
          >
            Add another
          </button>
          <button
            type="button"
            onClick={() => dialogRef.current?.close()}
            className="inline-flex h-10 items-center gap-2 rounded-lg bg-navy-800 px-5 text-sm font-semibold text-white shadow-sm hover:bg-navy-900"
          >
            <Icon name="check" className="h-4 w-4" />
            Use this cluster
          </button>
        </div>
      )}
    </dialog>
  );
}
