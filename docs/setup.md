# Setup guide

## 1. Prerequisites

| Tool | Why |
|------|-----|
| Python 3.12+ | FastAPI backend |
| Node.js 20+ | Next.js frontend |
| kubectl | The investigation layer runs kubectl (read-only commands) |
| A kubeconfig | Every context in it shows up in the dashboard |
| Docker (optional) | `docker compose up --build` |

No cluster yet? Create one with [kind](https://kind.sigs.k8s.io/):
`kind create cluster --name ai-agent-demo`, then deploy the
[failure scenarios](../k8s-scenarios/README.md).

## 2. Backend

```bash
cd backend
python -m venv .venv
.venv/bin/pip install -r requirements.txt     # Windows: .venv\Scripts\pip ...
cp .env.example .env
.venv/bin/uvicorn app.main:app --reload --port 8000
```

`backend/.env`:

| Variable | Required | Description |
|----------|----------|-------------|
| `OPENROUTER_API_KEY` | for AI | OpenRouter key (the one configured in your InsForge project's Model Gateway, or from openrouter.ai). Without it you get rule-based diagnoses. |
| `OPENROUTER_MODEL` | no | Any OpenRouter model id. Default `openai/gpt-4o-mini`. Examples: `anthropic/claude-sonnet-4.5`, `deepseek/deepseek-chat`. |
| `LLM_MAX_TOKENS` | no | Output token cap per AI answer, default 8000. "Reasoning" models (many `:free` ones) spend part of it on hidden thinking, and a low cap makes them return an empty or cut-off answer. |
| `LLM_TIMEOUT_SECONDS` | no | Seconds to wait for one AI call, default 90. Slow reasoning models can need more. |
| `KUBECONFIG_PATH` | no | Kubeconfig file. Empty = kubectl default (`~/.kube/config` / `$KUBECONFIG`). |
| `KUBECTL_TIMEOUT_SECONDS` | no | Per-command timeout, default 20. |
| `ALLOW_CLUSTER_MANAGEMENT` | no | `true` (default) lets the dashboard's **Add cluster** button run `aws` / `az` / `gcloud` / `kind` and edit the kubeconfig. Set `false` on shared or public deployments. |
| `CLUSTER_COMMAND_TIMEOUT_SECONDS` | no | Time limit for one "add cluster" command, default 90. |
| `INSFORGE_URL` | for login | InsForge project URL. Empty = local mode. |
| `INSFORGE_ANON_KEY` | no | Not needed by the backend today (it uses the user's token); kept for completeness. |
| `CORS_ORIGINS` | no | Comma separated frontend origins. Default `http://localhost:3000`. |

Check it: `curl http://localhost:8000/health` returns
`{"status":"healthy","service":"ai-kubernetes-agent"}`.

## 3. Frontend

```bash
cd frontend
cp .env.example .env.local
npm install
npm run dev
```

`frontend/.env.local`:

| Variable | Description |
|----------|-------------|
| `NEXT_PUBLIC_API_BASE_URL` | Backend URL, default `http://localhost:8000` |
| `NEXT_PUBLIC_INSFORGE_URL` | InsForge project URL. Empty = local mode (no login). |
| `NEXT_PUBLIC_INSFORGE_ANON_KEY` | InsForge anon key |

`NEXT_PUBLIC_*` values are compiled into the browser bundle, so rebuild
(`npm run build` / `docker compose build frontend`) after changing them.

## 4. InsForge (authentication, history, realtime)

1. Create or link a project from the repo root:
   ```bash
   npx -y @insforge/cli create      # new project
   # or
   npx -y @insforge/cli link        # existing project
   ```
   This writes `.insforge/project.json` (git-ignored; it contains an admin key).
2. Apply the database migrations (tables, row-level security, realtime trigger, channel and its permissions):
   ```bash
   npx -y @insforge/cli db migrations up --all
   ```
   This applies both files in [`migrations/`](../migrations/) in order. To use the dashboard
   SQL editor instead, paste them one after the other. Without the second file, anyone holding
   the public anon key could follow and fake other users' live progress.
3. Get the values:
   - URL: `oss_host` in `.insforge/project.json`
   - Anon key: `npx -y @insforge/cli secrets get ANON_KEY`
4. Set `INSFORGE_URL` in `backend/.env`, and `NEXT_PUBLIC_INSFORGE_URL` +
   `NEXT_PUBLIC_INSFORGE_ANON_KEY` in `frontend/.env.local`. Restart both.
5. If email verification uses links, add `http://localhost:3000/login` to the
   allowed redirect URLs of your InsForge auth settings.

What InsForge is used for:

| Feature | How |
|---------|-----|
| Authentication | Frontend signs in with `@insforge/sdk`; every API call sends the access token; FastAPI verifies it with `GET /api/auth/sessions/current`. |
| Investigation history | FastAPI inserts into `public.investigations` with the user's token. RLS limits each user to their own rows. |
| Realtime progress | FastAPI inserts step rows into `public.investigation_progress`; a trigger publishes them to channel `investigation:<id>`; the dashboard subscribes before starting the investigation. Only the signed-in owner can subscribe, and clients cannot publish. If realtime is unavailable the dashboard falls back to polling the backend. |

Notes:

- With email verification on (the default), new users must enter the 6-digit code sent to their inbox
  before they can sign in. The sign-up page asks for it.
- Each user only sees their own investigations. History is append-only for users; deleting an account
  deletes its history.
- Enabling RLS on `realtime.channels` denies every channel pattern that has no policy. If you add your
  own realtime channels to this project, add a subscribe policy for them too.

## 5. Docker

```bash
cp backend/.env.example backend/.env        # fill in keys
docker compose up --build
```

- Your `~/.kube/config` is mounted read-only. Use another file with
  `KUBECONFIG_HOST_PATH=/path/to/config docker compose up`.
- Local clusters (kind, minikube, k3d) listen on `127.0.0.1` on the host. The
  backend entrypoint rewrites those server addresses to `host.docker.internal`
  and keeps TLS verification against the original name (`tls-server-name`).
  Docker Desktop's built-in Kubernetes (`kubernetes.docker.internal`) works as-is.
- Cloud clusters that use exec credential plugins (`aws`, `gke-gcloud-auth-plugin`,
  `kubelogin`) need those binaries in the backend image; the default image only has kubectl.
  For those, run the backend outside Docker.
- Frontend build arguments come from your shell environment:
  `NEXT_PUBLIC_INSFORGE_URL=... NEXT_PUBLIC_INSFORGE_ANON_KEY=... docker compose up --build`.

## 6. Public deployment with InsForge

```bash
# Frontend (Next.js) -> InsForge hosting
cd frontend
npx -y @insforge/cli deployments env set NEXT_PUBLIC_INSFORGE_URL https://<app>.insforge.app
npx -y @insforge/cli deployments env set NEXT_PUBLIC_INSFORGE_ANON_KEY <anon-key>
npx -y @insforge/cli deployments env set NEXT_PUBLIC_API_BASE_URL https://<backend-url>
npx -y @insforge/cli deployments deploy .

# Backend (Docker) -> InsForge compute (needs flyctl on PATH for source mode)
cd backend
npx -y @insforge/cli compute deploy . --name ai-k8s-agent-api --port 8000 --env-file .env.production
```

Important: a hosted backend can only investigate clusters it can reach. A
kubeconfig pointing at `127.0.0.1` (kind, minikube) will not work from the
cloud. Use a cluster with a public or VPN-reachable API server, give the
backend a kubeconfig for it (mounted as a secret, with `KUBECONFIG_PATH`), and
use a read-only ServiceAccount (section 8). Set `CORS_ORIGINS` to the frontend URL.

## 7. Adding clusters from the dashboard

Click **Add** in the Clusters sidebar (or **Add your first cluster** when there is no
kubeconfig yet), choose where the cluster is, fill in the form and click **Add cluster**.
The backend does the rest and the cluster appears in the list, ready to investigate.

| Where is your cluster? | You enter | The backend runs |
|---|---|---|
| AWS EKS | cluster name, region, optional profile | `aws eks update-kubeconfig ...` |
| Azure AKS | resource group, cluster name, optional subscription | `az aks get-credentials ...` |
| Google GKE | cluster name, region or zone, project | `gcloud container clusters get-credentials ...` |
| Local: kind | kind cluster name | `kind get kubeconfig ...` (also through WSL on Windows) |
| API server URL + access token | URL, token, CA certificate | nothing, the entry is built directly |
| Paste or upload a kubeconfig | the file | nothing, every cluster in it is added |

Minikube and Docker Desktop add themselves to your kubeconfig, so they appear after a refresh.

Things to know:

- **The commands run on the backend machine.** The cloud CLIs must be installed there and already
  signed in (`aws configure` / `aws sso login`, `az login`, `gcloud auth login`). The dialog says
  when a CLI is missing and shows the exact command before it runs. Restart the backend after
  installing a CLI so it is found on the PATH.
- **Cloud clusters need their login helper at investigation time too:** `aws` for EKS,
  `kubelogin` for AKS, `gke-gcloud-auth-plugin` for GKE. The dialog warns when one is missing.
- **Your kubeconfig is never edited by the cloud CLIs directly.** They write to a temporary file;
  the backend checks it, merges it into a copy of your kubeconfig, validates the copy, keeps a
  backup (`config.bak-<time>`, last 5 kept) and then replaces the file in one step.
- **Same name twice:** you get a clear message and a "Replace the existing entry" option, which is
  how you refresh expired credentials. Use a different display name to keep both.
- **Pasted kubeconfigs must be self-contained.** Files that point to certificate files on another
  computer, or that run a program other than a known login helper (`aws`, `kubelogin`,
  `gke-gcloud-auth-plugin`, ...), are refused, because kubectl would run that program.
- **Tokens stay on the backend machine.** They are stored in the kubeconfig and never returned by
  the API. A read-only ServiceAccount token (section 8) is the safest choice.
- **Turn it off on shared or public servers** with `ALLOW_CLUSTER_MANAGEMENT=false`. Anyone who can
  use the dashboard could otherwise add clusters and make the backend run cloud CLIs as its user.

## 8. Least-privilege cluster access (recommended)

The agent only reads. For shared clusters give it a read-only identity
instead of your admin kubeconfig:

```bash
kubectl create serviceaccount ai-k8s-agent -n kube-system
kubectl create clusterrolebinding ai-k8s-agent-view --clusterrole=view --serviceaccount=kube-system:ai-k8s-agent
```

The built-in `view` role cannot read Secrets, which the agent never needs.
It does need `pods/log`, which `view` includes.

## Troubleshooting

| Message in the UI | Fix |
|-------------------|-----|
| Kubeconfig not found | Set `KUBECONFIG_PATH`, or create a cluster so `~/.kube/config` exists |
| Unable to connect to Kubernetes cluster | The cluster is stopped or unreachable from the backend (see the Docker notes) |
| Kubernetes rejected the credentials | Refresh your cloud CLI login; tokens in the kubeconfig expired |
| AI reasoning unavailable ... rule-based diagnosis | Set or fix `OPENROUTER_API_KEY` / `OPENROUTER_MODEL` |
| Please sign in | Session expired; sign in again |
| Could not load investigation history | Apply the InsForge migration |
| Cannot reach the backend | Start the backend; check `NEXT_PUBLIC_API_BASE_URL` |
