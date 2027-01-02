#!/usr/bin/env bash
# Wait for, check and open MLflow on the local kind cluster.
# Argo CD installs it from deploy/apps; nothing is installed from here.
# Usage: scripts/mlflow.sh <wait|status|ui>
set -euo pipefail

# The cluster that scripts/cluster.sh creates. Every kubectl call names it, so a different
# current context cannot send a command to another cluster.
readonly KUBE_CONTEXT="kind-dawnline"
# Both must match metadata and the destination namespace in deploy/apps/mlflow.yaml.
readonly ARGOCD_NAMESPACE="argocd"
readonly APPLICATION="mlflow"
readonly NAMESPACE="mlflow"
# Named by MLflow's chart: the application's name, then the chart's name.
readonly SERVICE="mlflow-mlflow"
# The chart's default port for the server.
readonly SERVER_PORT=5000
readonly UI_PORT="${UI_PORT:-5000}"
# Argo CD creates the application last, once the shared storage and every tool before it
# are healthy, which on a new cluster means after their images are downloaded.
readonly APPLICATION_APPEAR_SECONDS=1800
# A new cluster has no images cached, and MLflow's image is large.
readonly READY_TIMEOUT="900s"

usage() {
  cat <<USAGE
Usage: scripts/mlflow.sh <command>

Commands:
  wait       Wait until Argo CD has installed MLflow and it is ready. Argo CD installs it
             after the shared storage. Changes nothing, so it is safe to run at any time.
  status     Show Argo CD's application, the deployment, the copied passwords and keys, and
             pods that are not ready
  ui         Forward MLflow to http://localhost:${UI_PORT} until you press Ctrl+C (set UI_PORT
             to use another port). While it runs, training sends its runs there with
             MLFLOW_TRACKING_URI=http://localhost:${UI_PORT}

Argo CD installs MLflow after: scripts/cluster.sh create
To remove it, remove deploy/apps/mlflow.yaml and push; Argo CD uninstalls it. Its runs and
models stay in the shared storage (scripts/storage.sh) and come back with the next install.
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
      die "Argo CD has no application '${APPLICATION}'. It is created once the shared" \
        "storage is healthy; see scripts/storage.sh status"
    sleep 5
  done

  echo "Waiting for MLflow. Watch progress from another terminal with:"
  echo "  scripts/mlflow.sh status"
  # Synced means every object was applied; Healthy means every applied object is ready.
  kctl wait --for=jsonpath='{.status.sync.status}'=Synced "${application}" \
    -n "${ARGOCD_NAMESPACE}" --timeout="${READY_TIMEOUT}"
  kctl wait --for=jsonpath='{.status.health.status}'=Healthy "${application}" \
    -n "${ARGOCD_NAMESPACE}" --timeout="${READY_TIMEOUT}"

  echo
  echo "MLflow is ready. Open it with: scripts/mlflow.sh ui"
}

cmd_status() {
  echo "== Argo CD application =="
  kctl get "application.argoproj.io/${APPLICATION}" -n "${ARGOCD_NAMESPACE}" ||
    echo "Argo CD has not created it yet; it waits for the shared storage."

  if ! kctl get namespace "${NAMESPACE}" >/dev/null 2>&1; then
    echo
    echo "MLflow is not installed yet. Wait for Argo CD with: scripts/mlflow.sh wait"
    return
  fi

  echo
  echo "== Deployments =="
  kctl get deployments -n "${NAMESPACE}"

  echo
  echo "== Database address and storage keys, copied by External Secrets =="
  kctl get externalsecrets.external-secrets.io -n "${NAMESPACE}"

  echo
  echo "== Pods that are not Running or Completed =="
  kctl get pods -n "${NAMESPACE}" --field-selector=status.phase!=Running,status.phase!=Succeeded
}

cmd_ui() {
  echo "MLflow: http://localhost:${UI_PORT}  (Ctrl+C to stop)"
  kctl port-forward -n "${NAMESPACE}" "svc/${SERVICE}" "${UI_PORT}:${SERVER_PORT}"
}

main() {
  local command="${1:-}"
  case "${command}" in
    wait | status | ui)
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
