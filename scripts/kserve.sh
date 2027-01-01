#!/usr/bin/env bash
# Wait for and check KServe, which serves models, on the local kind cluster.
# Argo CD installs it from deploy/apps, after the networking layer it depends on; nothing is
# installed from here.
# Usage: scripts/kserve.sh <wait|status>
set -euo pipefail

# The cluster that scripts/cluster.sh creates. Every kubectl call names it, so a different
# current context cannot send a command to another cluster.
readonly KUBE_CONTEXT="kind-dawnline"
readonly KSERVE_NAMESPACE="kserve"
# Both must match metadata in deploy/apps/kserve.yaml.
readonly ARGOCD_NAMESPACE="argocd"
readonly APPLICATION="kserve"
# Argo CD creates the application only once cert-manager and Envoy Gateway are healthy, which
# on a new cluster means after their images are downloaded.
readonly APPLICATION_APPEAR_SECONDS=900
# A new cluster has no images cached.
readonly READY_TIMEOUT="600s"

usage() {
  cat <<USAGE
Usage: scripts/kserve.sh <command>

Commands:
  wait       Wait until Argo CD has installed KServe and it is ready. Changes nothing, so it
             is safe to run at any time.
  status     Show Argo CD's application, KServe's deployment, served models and pods that
             are not ready

Argo CD installs KServe after: scripts/cluster.sh create
Served models are reached through the gateway: scripts/networking.sh forward
To remove KServe, delete every served model first, while its controller still runs to
release them. Then remove deploy/apps/kserve.yaml and push; Argo CD uninstalls it.
USAGE
}

die() {
  echo "error: $*" >&2
  exit 1
}

kctl() {
  kubectl --context "${KUBE_CONTEXT}" "$@"
}

require_tools() {
  command -v kubectl >/dev/null 2>&1 || die "kubectl is not on the PATH"
}

require_cluster() {
  kctl get nodes >/dev/null 2>&1 ||
    die "cannot reach the cluster '${KUBE_CONTEXT}'. Create or start it with scripts/cluster.sh"
}

cmd_wait() {
  local application="application.argoproj.io/${APPLICATION}"
  local deadline=$((SECONDS + APPLICATION_APPEAR_SECONDS))
  until kctl get "${application}" -n "${ARGOCD_NAMESPACE}" >/dev/null 2>&1; do
    ((SECONDS < deadline)) ||
      die "Argo CD has no application '${APPLICATION}'. It is created once the networking" \
        "layer is healthy; see scripts/networking.sh status"
    sleep 5
  done
  # Synced means every object was applied; Healthy means every applied object is ready.
  kctl wait --for=jsonpath='{.status.sync.status}'=Synced "${application}" \
    -n "${ARGOCD_NAMESPACE}" --timeout="${READY_TIMEOUT}"
  kctl wait --for=jsonpath='{.status.health.status}'=Healthy "${application}" \
    -n "${ARGOCD_NAMESPACE}" --timeout="${READY_TIMEOUT}"

  echo
  echo "KServe is ready. Check it with: scripts/kserve.sh status"
}

cmd_status() {
  echo "== Argo CD application =="
  kctl get "application.argoproj.io/${APPLICATION}" -n "${ARGOCD_NAMESPACE}" ||
    echo "Argo CD has not created it yet; it waits for the networking layer."

  if ! kctl get namespace "${KSERVE_NAMESPACE}" >/dev/null 2>&1; then
    echo
    echo "KServe is not installed yet. Wait for Argo CD with: scripts/kserve.sh wait"
    return
  fi

  echo
  echo "== Deployments in ${KSERVE_NAMESPACE} =="
  kctl get deployments -n "${KSERVE_NAMESPACE}"

  echo
  echo "== Served models (InferenceServices), all namespaces =="
  kctl get inferenceservices --all-namespaces

  echo
  echo "== Pods in ${KSERVE_NAMESPACE} that are not Running or Completed =="
  kctl get pods -n "${KSERVE_NAMESPACE}" --field-selector=status.phase!=Running,status.phase!=Succeeded
}

main() {
  local command="${1:-}"
  case "${command}" in
    wait | status)
      require_tools
      require_cluster
      "cmd_${command}"
      ;;
    -h | --help | help | "")
      usage
      ;;
    *)
      usage >&2
      die "unknown command: ${command}"
      ;;
  esac
}

main "$@"
