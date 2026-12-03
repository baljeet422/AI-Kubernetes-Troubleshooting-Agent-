"""Fix Recommendation Engine.

- `rule_based_fix(signal, context)`: practical, Kubernetes-specific fix for a
  signal (used when the LLM is unavailable and to fill gaps in LLM answers).
- `normalize_commands(commands, context)`: clean LLM-provided kubectl commands
  and pin them to the investigated cluster with --context.
"""

import json
import re
import shlex

MAX_COMMANDS = 6
_MEMORY_RE = re.compile(r"^(\d+(?:\.\d+)?)([KMGT]i?|[kmgt]|)$")
_MEMORY_FACTORS = {"": 1, "k": 1e3, "K": 1e3, "M": 1e6, "G": 1e9, "T": 1e12,
                   "Ki": 1024, "Mi": 1024 ** 2, "Gi": 1024 ** 3, "Ti": 1024 ** 4}


def bump_memory(quantity: str | None) -> str:
    """Double a memory quantity (min 256Mi). '64Mi' -> '256Mi', '512Mi' -> '1Gi'."""
    if not quantity:
        return "512Mi"
    m = _MEMORY_RE.match(str(quantity).strip())
    if not m:
        return "512Mi"
    num_bytes = float(m.group(1)) * _MEMORY_FACTORS.get(m.group(2), 1) * 2
    mib = max(256, int(num_bytes / 1024 ** 2))
    return f"{mib // 1024}Gi" if mib >= 1024 and mib % 1024 == 0 else f"{mib}Mi"


def normalize_commands(commands: list[str], context: str) -> list[str]:
    out: list[str] = []
    for raw in commands:
        cmd = raw.strip().strip("`").strip()
        cmd = re.sub(r"^(\$|>|PS>)\s*", "", cmd)
        if not cmd.startswith("kubectl "):
            continue
        if "--context" not in cmd:
            cmd = cmd.replace("kubectl ", f"kubectl --context {shlex.quote(context)} ", 1)
        if cmd not in out:
            out.append(cmd)
    return out[:MAX_COMMANDS]


_READ_ONLY = re.compile(r"^kubectl(\s+--context\s+\S+)?\s+(get|describe|logs|top|rollout\s+status|rollout\s+history)\b")


def is_read_only(command: str) -> bool:
    return bool(_READ_ONLY.match(command.strip()))


def _workload_ref(resource: dict) -> str:
    kind = (resource.get("kind") or "Pod").lower()
    return f"{kind}/{resource.get('name')}"


def rule_based_fix(signal: dict, context: str) -> dict:
    """Return {root_cause, explanation, fix, commands, prevention, yaml_patch}."""
    cat = signal["category"]
    res = signal["resource"]
    ns = res.get("namespace") or "default"
    d = signal.get("details") or {}
    pod = (signal.get("pods") or [res.get("name")])[0]
    ref = _workload_ref(res)
    container = d.get("container") or "app"
    k = f"kubectl --context {shlex.quote(context)}"
    name = res.get("name")

    if cat == "missing_env":
        env_vars = d.get("env_vars") or ["<MISSING_VAR>"]
        var = env_vars[0]
        secret = f"{name}-secrets"
        return {
            "root_cause": f"{', '.join(env_vars)} environment variable missing",
            "explanation": (f"The container '{container}' in {ref} crashes at startup because the application "
                            f"requires {', '.join(env_vars)}, which is not defined in the pod spec. "
                            "Kubernetes keeps restarting it, which produces CrashLoopBackOff."),
            "fix": f"Store {var} in a Secret and reference it from the {res.get('kind', 'workload')} spec.",
            "commands": [
                f"{k} create secret generic {secret} -n {ns} --from-literal={var}=<value>",
                f"{k} set env {ref} -n {ns} --from=secret/{secret}",
                f"{k} rollout status {ref} -n {ns}",
            ],
            "yaml_patch": (f"env:\n  - name: {var}\n    valueFrom:\n      secretKeyRef:\n"
                           f"        name: {secret}\n        key: {var}"),
            "prevention": "Validate required environment variables at startup and keep them in Secrets/ConfigMaps managed with the manifest.",
        }

    if cat == "config_error":
        refs = d.get("missing_refs") or ["the referenced Secret/ConfigMap"]
        return {
            "root_cause": f"Referenced {refs[0]} not found",
            "explanation": (f"Kubernetes cannot create container '{container}' because the pod references "
                            f"{', '.join(refs)}, which does not exist (CreateContainerConfigError)."),
            "fix": "Create the missing Secret/ConfigMap (or fix the name/key referenced in the deployment).",
            "commands": [
                f"{k} get secrets,configmaps -n {ns}",
                f"{k} describe pod {pod} -n {ns}",
                f"{k} create secret generic <name> -n {ns} --from-literal=<KEY>=<value>",
            ],
            "yaml_patch": None,
            "prevention": "Deploy Secrets/ConfigMaps before the workloads that use them (e.g. same Helm release or kustomization).",
        }

    if cat == "image_pull":
        image = d.get("image") or "<image>"
        repo = image.rsplit(":", 1)[0] if ":" in image.split("/")[-1] else image
        return {
            "root_cause": f"Invalid image or tag: {image}",
            "explanation": (f"The kubelet cannot pull image '{image}' for container '{container}'. "
                            "The tag does not exist, the repository name is wrong, or the registry requires credentials."),
            "fix": "Update the deployment to an image tag that exists (or add an imagePullSecret for private registries).",
            "commands": [
                f"{k} describe pod {pod} -n {ns}",
                f"{k} set image {ref} {container}={repo}:<valid-tag> -n {ns}",
                f"{k} rollout status {ref} -n {ns}",
            ],
            "yaml_patch": f"containers:\n  - name: {container}\n    image: {repo}:<valid-tag>",
            "prevention": "Pin image tags that are pushed by CI and validate them before deploying (e.g. admission policy or CI check).",
        }

    if cat == "oom_killed":
        limits = ((d.get("resources") or {}).get("limits") or {})
        current = limits.get("memory")
        new = bump_memory(current)
        return {
            "root_cause": "Container exceeded memory limit (OOMKilled)",
            "explanation": (f"Container '{container}' used more memory than its limit "
                            f"({current or 'not set'}) and was killed by the kernel OOM killer."),
            "fix": f"Increase the memory request/limit (suggested limit: {new}) or reduce the app's memory usage.",
            "commands": [
                f"{k} set resources {ref} -n {ns} -c {container} --limits=memory={new} --requests=memory={new}",
                f"{k} rollout status {ref} -n {ns}",
                f"{k} top pod -n {ns}",
            ],
            "yaml_patch": f"resources:\n  requests:\n    memory: {new}\n  limits:\n    memory: {new}",
            "prevention": "Set requests/limits from observed usage (metrics-server / VPA recommendations) and alert on memory near the limit.",
        }

    if cat in ("pending", "resource_exhaustion"):
        return {
            "root_cause": "Pods cannot be scheduled - insufficient cluster resources" if cat == "resource_exhaustion"
            else "Pod stuck in Pending",
            "explanation": "The scheduler could not place the pod on any node. See the FailedScheduling event for the exact reason "
                           "(insufficient CPU/memory, taints, node selectors or affinity).",
            "fix": "Lower the pod's CPU/memory requests, add node capacity, or fix node selectors/tolerations.",
            "commands": [
                f"{k} describe pod {pod} -n {ns}",
                f"{k} describe nodes",
                f"{k} set resources {ref} -n {ns} -c {container} --requests=cpu=100m,memory=128Mi",
            ],
            "yaml_patch": None,
            "prevention": "Right-size requests, use ResourceQuotas/LimitRanges, and enable cluster autoscaling.",
        }

    if cat == "storage":
        return {
            "root_cause": "Volume could not be mounted",
            "explanation": "The pod is waiting for a volume (PVC, Secret or ConfigMap volume) that cannot be bound or mounted.",
            "fix": "Check the PersistentVolumeClaim status / StorageClass and that referenced volumes exist.",
            "commands": [
                f"{k} get pvc -n {ns}",
                f"{k} describe pod {pod} -n {ns}",
                f"{k} get storageclass",
            ],
            "yaml_patch": None,
            "prevention": "Use a default StorageClass and deploy volume dependencies together with the workload.",
        }

    if cat == "selector_mismatch":
        selector = d.get("selector") or {}
        similar = next((sp for sp in d.get("similar_pods") or [] if sp.get("mismatched_keys")), None)
        new_selector = dict(selector)
        if similar:
            for key, diff in similar["mismatched_keys"].items():
                new_selector[key] = diff["pod_has"]
        patch = json.dumps({"spec": {"selector": new_selector}})
        return {
            "root_cause": "Service selector does not match pod labels",
            "explanation": (f"Service {ns}/{name} selects {selector}, but no pod has those labels"
                            + (f" (pod {similar['pod']} has {similar['mismatched_keys']})" if similar else "")
                            + ". The service therefore has no endpoints and traffic fails."),
            "fix": "Update the service selector to match the pod labels (or fix the labels in the pod template).",
            "commands": [
                f"{k} get pods -n {ns} --show-labels",
                f"{k} patch service {name} -n {ns} -p '{patch}'",
                f"{k} get endpointslices -n {ns} -l kubernetes.io/service-name={name}",
            ],
            "yaml_patch": "selector:\n" + "\n".join(f"  {kk}: {vv}" for kk, vv in new_selector.items()),
            "prevention": "Generate service selectors and pod labels from the same values (Helm/kustomize commonLabels).",
        }

    if cat == "no_endpoints":
        return {
            "root_cause": "Service has no ready endpoints",
            "explanation": f"Pods match service {ns}/{name}, but none of them are Ready, so the service routes traffic nowhere.",
            "fix": "Fix the readiness of the backing pods (check readiness probe and application health).",
            "commands": [
                f"{k} get endpointslices -n {ns} -l kubernetes.io/service-name={name}",
                f"{k} get pods -n {ns} -o wide",
                f"{k} describe service {name} -n {ns}",
            ],
            "yaml_patch": None,
            "prevention": "Alert on services with zero ready endpoints.",
        }

    if cat == "probe_failure":
        return {
            "root_cause": "Readiness/Liveness probe failing",
            "explanation": (f"The probe on container '{container}' fails, so the pod is never Ready (readiness) "
                            "or is restarted repeatedly (liveness). Usually the path/port is wrong or the app needs more startup time."),
            "fix": "Correct the probe path/port or increase initialDelaySeconds / use a startupProbe.",
            "commands": [
                f"{k} describe pod {pod} -n {ns}",
                f"{k} logs {pod} -n {ns} -c {container}",
                f"{k} edit {ref} -n {ns}",
            ],
            "yaml_patch": ("readinessProbe:\n  httpGet:\n    path: /healthz\n    port: <container-port>\n"
                           "  initialDelaySeconds: 10\n  periodSeconds: 10"),
            "prevention": "Add a startupProbe for slow-starting apps and test probe endpoints in CI.",
        }

    if cat == "rollout_failure":
        return {
            "root_cause": "Deployment rollout failed",
            "explanation": f"Deployment {ns}/{name} did not reach its desired replica count within the progress deadline.",
            "fix": "Inspect the new ReplicaSet's pods; roll back if the new version is broken.",
            "commands": [
                f"{k} rollout status deployment/{name} -n {ns}",
                f"{k} describe deployment {name} -n {ns}",
                f"{k} rollout undo deployment/{name} -n {ns}",
            ],
            "yaml_patch": None,
            "prevention": "Use readiness probes and progressive delivery so broken versions do not replace healthy ones.",
        }

    if cat == "dns_failure":
        return {
            "root_cause": "DNS resolution failing",
            "explanation": "The application cannot resolve a hostname. Either CoreDNS is unhealthy or the target service name is wrong.",
            "fix": "Check CoreDNS health and verify the hostname (<service>.<namespace>.svc.cluster.local) exists.",
            "commands": [
                f"{k} get pods -n kube-system -l k8s-app=kube-dns",
                f"{k} logs -n kube-system -l k8s-app=kube-dns --tail=50",
                f"{k} get svc -A",
            ],
            "yaml_patch": None,
            "prevention": "Use fully qualified service names and monitor CoreDNS.",
        }

    if cat == "connection_failure":
        return {
            "root_cause": "Application cannot connect to a dependency",
            "explanation": f"Logs of {ref} show connection failures to a dependency (database, API or service) during startup.",
            "fix": "Verify the dependency is running, its Service has endpoints, and the connection host/port configured in the app is correct.",
            "commands": [
                f"{k} logs {pod} -n {ns} --previous",
                f"{k} get svc,endpointslices -n {ns}",
                f"{k} describe pod {pod} -n {ns}",
            ],
            "yaml_patch": None,
            "prevention": "Add retries with backoff on startup and readiness checks for dependencies.",
        }

    if cat == "port_mismatch":
        return {
            "root_cause": "Service targetPort does not match container port",
            "explanation": f"Service {ns}/{name} forwards to a port that the selected pods do not expose.",
            "fix": "Set the service targetPort to the port the container listens on.",
            "commands": [
                f"{k} describe service {name} -n {ns}",
                f"{k} get pods -n {ns} -o jsonpath='{{.items[*].spec.containers[*].ports}}'",
                f"{k} edit service {name} -n {ns}",
            ],
            "yaml_patch": None,
            "prevention": "Use named ports in both the pod template and the service.",
        }

    # crash_loop / other
    return {
        "root_cause": "Container keeps crashing (CrashLoopBackOff)",
        "explanation": (f"Container '{container}' in {ref} exits shortly after starting "
                        f"({d.get('restarts', 0)} restarts). The previous container logs contain the reason."),
        "fix": "Read the previous container logs, fix the application/config error, then redeploy.",
        "commands": [
            f"{k} logs {pod} -n {ns} -c {container} --previous",
            f"{k} describe pod {pod} -n {ns}",
            f"{k} rollout restart {ref} -n {ns}",
        ],
        "yaml_patch": None,
        "prevention": "Add startup validation and clear error logging so crashes are self-explanatory.",
    }
