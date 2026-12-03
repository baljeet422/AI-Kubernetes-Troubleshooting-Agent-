# Kubernetes failure scenarios

Intentionally broken workloads for testing the agent against real failures.
Everything is created in the `ai-agent-demo` namespace.

| File | Scenario | Expected root cause | Expected fix |
|------|----------|---------------------|--------------|
| `01-crashloop-missing-env.yaml` | CrashLoopBackOff | `DATABASE_URL` environment variable missing | Add the missing secret/configmap value |
| `02-imagepull-wrong-tag.yaml` | ImagePullBackOff | Invalid image tag `nginx:1.99.99-doesnotexist` | Update the deployment image |
| `03-oomkilled-low-memory.yaml` | OOMKilled | Container exceeded its 64Mi memory limit | Increase memory requests/limits |
| `04-service-selector-mismatch.yaml` | Service selector mismatch | Service selects `app=checkout-svc`, pods have `app=checkout` | Update the service selector |

## Run them

```bash
# 1. A local cluster (any works; kind shown here)
kind create cluster --name ai-agent-demo --config k8s-scenarios/kind-cluster.yaml

# 2. Deploy all scenarios
kubectl apply -f k8s-scenarios/

# 3. Wait ~1 minute so the failures show up
kubectl get pods -n ai-agent-demo
```

Then open the dashboard, click the `kind-ai-agent-demo` cluster, choose the
`ai-agent-demo` namespace and click **Investigate Cluster**.

The agent reports the most severe problem as the root cause and lists the
others under "Other issues found". To test one scenario at a time, apply only
the namespace file plus that scenario:

```bash
kubectl apply -f k8s-scenarios/00-namespace.yaml -f k8s-scenarios/03-oomkilled-low-memory.yaml
```

## kind inside WSL2 (Windows)

If Docker runs inside WSL Ubuntu and the app runs on Windows:

```bash
# in Ubuntu
kind create cluster --name ai-agent-demo --config k8s-scenarios/kind-cluster.yaml
kind get kubeconfig --name ai-agent-demo > /mnt/c/Users/<you>/.kube/config   # only if that file doesn't exist yet
```

`kind-cluster.yaml` pins the API server to `127.0.0.1:6443`, which WSL forwards
to Windows, so Windows `kubectl` and the backend can reach it. Keep an Ubuntu
terminal open while you work: WSL shuts down when idle, and the cluster stops with it.

## Clean up

```bash
kubectl delete namespace ai-agent-demo
```
