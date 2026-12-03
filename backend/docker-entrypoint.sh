#!/bin/sh
# Make a host kubeconfig usable from inside the container.
#
# Local clusters (kind, minikube, k3d, Docker Desktop) point at 127.0.0.1 /
# localhost, which inside a container means the container itself. When
# KUBECONFIG_SOURCE is mounted, we copy it and rewrite those servers to
# host.docker.internal while keeping TLS verification against the original
# hostname (tls-server-name).
set -e

SOURCE="${KUBECONFIG_SOURCE:-/kube/config}"
TARGET="/tmp/kubeconfig"

if [ -f "$SOURCE" ]; then
  cp "$SOURCE" "$TARGET"
  chmod 600 "$TARGET"
  export KUBECONFIG_PATH="$TARGET"

  if [ "${REWRITE_LOCALHOST_SERVERS:-true}" = "true" ]; then
    kubectl --kubeconfig "$TARGET" config view \
      -o jsonpath='{range .clusters[*]}{.name}{"\t"}{.cluster.server}{"\n"}{end}' |
    while IFS="$(printf '\t')" read -r name server; do
      [ -z "$name" ] && continue
      host=$(echo "$server" | sed -E 's#^https?://([^:/]+).*#\1#')
      case "$host" in
        127.0.0.1|localhost)
          new_server=$(echo "$server" | sed -E "s#://[^:/]+#://host.docker.internal#")
          kubectl --kubeconfig "$TARGET" config set-cluster "$name" \
            --server="$new_server" --tls-server-name="$host" >/dev/null
          echo "kubeconfig: cluster '$name' $server -> $new_server (tls-server-name=$host)"
          ;;
      esac
    done
  fi
else
  echo "kubeconfig: $SOURCE not mounted - cluster list will be empty until you mount ~/.kube/config"
fi

exec "$@"
