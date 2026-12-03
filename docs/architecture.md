# Architecture

```mermaid
sequenceDiagram
    actor User
    participant UI as Next.js dashboard
    participant IF as InsForge
    participant API as FastAPI orchestrator
    participant K8s as Investigation layer (kubectl)
    participant AI as AI agent
    participant OR as OpenRouter

    User->>UI: Sign in
    UI->>IF: signInWithPassword
    User->>UI: Click "Investigate" on a cluster
    UI->>IF: realtime.subscribe("investigation:<id>")
    UI->>API: POST /investigate {context, namespace, investigation_id} + Bearer token
    API->>IF: GET /api/auth/sessions/current (verify user)
    API->>K8s: pods, logs, events, deployments, network
    K8s-->>API: structured evidence
    API->>IF: insert investigation_progress rows (trigger publishes to channel)
    IF-->>UI: progress events (live checklist)
    API->>AI: diagnose(evidence)
    AI->>AI: detect signals (rule-based correlation)
    AI->>OR: chat/completions (Senior SRE prompt, JSON answer)
    OR-->>AI: root cause, fix, commands, confidence
    AI-->>API: diagnosis
    API->>IF: insert investigations row (history)
    API-->>UI: diagnosis + evidence
    UI-->>User: Root cause card + history table
```

## Backend layout

```text
backend/app/
├── main.py                     FastAPI app, CORS, error handlers
├── core/                       settings (.env), logging, friendly AppError types
├── api/
│   ├── health.py               GET /health, GET /config
│   ├── clusters.py             GET /clusters, /clusters/health, /clusters/namespaces
│   ├── investigate.py          POST /investigate, GET /investigations[/{id}[/progress]]
│   └── deps.py                 current_user (InsForge token check)
├── kubernetes/                 Investigation layer - kubectl only, no Kubernetes SDK
│   ├── kubectl.py              Kubectl Executor (argument lists, timeouts, read-only verbs, error classification)
│   ├── cluster_manager.py      kubeconfig contexts + reachability probes
│   ├── providers.py            "Add cluster" options (EKS, AKS, GKE, kind, URL + token, kubeconfig) and their commands
│   ├── kubeconfig_store.py     safe kubeconfig merge: safety checks, validation, backup, atomic write
│   ├── pod_inspector.py        CrashLoopBackOff, ImagePullBackOff, Pending, Error, OOMKilled, stuck ContainerCreating, NotReady
│   ├── logs_collector.py       relevant log lines only (previous container for restarts), secrets redacted
│   ├── events_analyzer.py      Warning events grouped and categorized
│   ├── deployment_inspector.py replicas, conditions, rollout failures
│   └── network_inspector.py    selector mismatch, missing endpoints, port mismatch, CoreDNS health
├── ai/                         AI Kubernetes Agent
│   ├── root_cause_analyzer.py  correlates evidence into ranked signals; parses/validates LLM JSON
│   ├── prompt_builder.py       Senior-SRE system prompt + evidence sections
│   ├── llm_client.py           OpenRouter over HTTPX: timeouts, retries with backoff, clean errors
│   ├── fix_recommender.py      kubectl commands / YAML patches per problem, pinned with --context
│   ├── confidence.py           evidence-based score blended with the LLM score
│   └── agent.py                orchestrates the above, healthy short-circuit, rule-based fallback
├── services/
│   ├── investigation_service.py  preflight checks + runs the 5 collectors in order
│   ├── progress.py               step tracking (memory + InsForge realtime)
│   ├── cluster_service.py        adds a cluster: validate, run command, merge, verify reachability
│   └── insforge.py               auth verification, history, progress over InsForge REST
└── models/schemas.py           request validation (namespace names, UUIDs)
```

## How a diagnosis is produced

1. **Preflight.** The kubeconfig exists, the context is one of its contexts,
   `kubectl version` reaches the API server, and the namespace exists. Any
   failure stops early with a friendly error (title, message, "please verify" hints).
2. **Evidence.** The five collectors run in order. A collector that fails
   (for example RBAC forbids events) records its error and the run continues.
3. **Signals.** `detect_signals` correlates the evidence per workload: pod state,
   matching log categories (missing env var, DNS, connection failure, OOM),
   pod events, deployment status and service checks. Replicas of one Deployment
   merge into one signal. Signals are ranked by severity and by how many
   independent sources confirm them.
4. **No signals** means the cluster is healthy. The LLM is not called.
5. **LLM.** The prompt contains the ranked signals and every evidence section,
   with a strict JSON answer format and temperature 0. Env var values are never
   collected, and log lines are redacted (`password=***`) before they reach the model.
6. **Fallback.** If OpenRouter is not configured, fails after retries, or
   returns unparseable output, the top signal is turned into a rule-based
   diagnosis and the UI shows a warning saying so.
7. **Fix and confidence.** LLM commands are cleaned (only `kubectl ...`) and
   pinned to the investigated cluster with `--context`. If the LLM gives fewer than
   two commands, read-only verification commands are added. Confidence is
   `0.6 × LLM + 0.4 × evidence score`, lowered when the LLM disagrees with the
   top signal or when evidence sources were missing.

## API

| Method | Path | Description |
|--------|------|-------------|
| GET | `/health` | `{"status": "healthy", "service": "ai-kubernetes-agent"}` |
| GET | `/config` | auth mode, AI enabled, model (no secrets) |
| GET | `/clusters` | all kubeconfig contexts |
| GET | `/clusters/health?context=` | reachability of one or all contexts |
| GET | `/clusters/namespaces?context=` | namespaces of a cluster |
| GET | `/clusters/providers` | where a cluster can come from, the fields to ask for, and whether each CLI is installed |
| POST | `/clusters/add` | body `{provider, values, context_name?, replace_existing?}` - adds a cluster to the kubeconfig |
| POST | `/investigate` | body `{context?, namespace?, investigation_id?}` - runs the full investigation |
| GET | `/investigations` | recent history for the signed-in user |
| GET | `/investigations/{id}` | one investigation including the stored diagnosis |
| GET | `/investigations/{id}/progress` | step progress (polling fallback) |

All endpoints except `/health` and `/config` require `Authorization: Bearer <InsForge access token>`
when InsForge is configured.

Example `POST /investigate` response (trimmed):

```json
{
  "status": "success",
  "investigation_id": "6eb859fc-e842-4902-8dd9-7f3f92b2edb5",
  "context": "kind-ai-agent-demo",
  "namespace": "ai-agent-demo",
  "result": "issue_found",
  "diagnosis": {
    "root_cause": "DATABASE_URL environment variable missing",
    "category": "missing_env",
    "explanation": "The payment container exits at startup because DATABASE_URL is not set...",
    "fix": "Store DATABASE_URL in a Secret and reference it from the Deployment spec.",
    "kubectl_command": "kubectl --context kind-ai-agent-demo create secret generic ...",
    "kubectl_commands": ["..."],
    "yaml_patch": "env:\n  - name: DATABASE_URL\n    valueFrom: ...",
    "prevention": "Validate required environment variables at startup...",
    "confidence": 94,
    "confidence_reasoning": ["Pod state = CrashLoopBackOff", "Logs name the missing variable(s): DATABASE_URL"],
    "secondary_issues": ["OOMKilled: Deployment ai-agent-demo/report-generator"],
    "source": "ai",
    "warnings": []
  },
  "steps": [{"step": "pods", "label": "Checking Pods", "status": "done", "message": "4 unhealthy of 5 pod(s)"}],
  "investigation": {"pods": {}, "logs": {}, "events": {}, "deployments": {}, "network": {}}
}
```

## Frontend theme

The UI uses two colour scales defined once in `frontend/src/app/globals.css`:

| Scale | Used for | Base |
|-------|----------|------|
| `navy-50 … navy-950` | header, control panel, primary buttons, headings, code blocks | `navy-900` / `navy-950` |
| `sage-50 … sage-900` | page background, accents, selected states, success, call-to-action button | `sage-300` (`#a9c4a6`) |

Use `bg-navy-800`, `text-sage-700` and so on in components instead of raw colours. Red and amber are
kept on purpose for errors and warnings so problems stand out. To re-tint the whole app, change the
hex values in `globals.css`.

## Security notes

- Adding clusters (`/clusters/add`) runs `aws`, `az`, `gcloud` or `kind` with argument lists
  (never a shell). Every value must match a strict pattern that rejects leading dashes and shell
  characters. The result is safety-checked and merged into the kubeconfig with a backup. It can
  be switched off with `ALLOW_CLUSTER_MANAGEMENT=false`.
- kubectl runs with argument lists (no shell) and only read-only verbs
  (`get`, `describe`, `logs`, `version`, `config`, ...). Context names are
  checked against the kubeconfig; namespaces must be valid DNS-1123 labels.
- Secrets stay in env files; the OpenRouter key is never logged or sent to the browser.
- InsForge tables use row-level security: users read and insert only their own rows;
  history is append-only.
- Realtime: only the signed-in owner of an investigation can subscribe to
  `investigation:<id>` (RLS on `realtime.channels`). An id nobody has written to yet
  can also be joined, which is the moment the dashboard subscribes, right before
  it starts the run. Ids are random UUIDs. Clients cannot publish
  (RLS on `realtime.messages`); only the database trigger sends progress events. A
  guard trigger stops anyone from writing progress or history rows for an
  investigation that another user owns.
