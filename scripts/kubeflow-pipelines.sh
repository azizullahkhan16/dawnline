#!/usr/bin/env bash
# Install, check, open and remove Kubeflow Pipelines on the local kind cluster.
# Usage: scripts/kubeflow-pipelines.sh <install|status|ui|uninstall> [--yes]
set -euo pipefail

# The cluster that scripts/cluster.sh creates. Every kubectl call names it, so a different
# current context cannot send this install to another cluster.
readonly KUBE_CONTEXT="kind-dawnline"
readonly NAMESPACE="kubeflow"
# The class the install's volume claims ask for; scripts/cluster.sh create applies it.
readonly STORAGE_CLASS="retained"
# Kubeflow's cache deployer registers this webhook itself when it starts, so it is in neither
# kustomize folder and deleting those folders' objects leaves it behind.
readonly CACHE_WEBHOOK="cache-webhook-${NAMESPACE}"
# A new cluster has no images cached, and this install pulls about fifteen.
readonly READY_TIMEOUT="1200s"
readonly UI_PORT="${UI_PORT:-8080}"

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
readonly REPO_ROOT
readonly MANIFESTS="${REPO_ROOT}/deploy/platform/kubeflow-pipelines"

usage() {
  cat <<EOF
Usage: scripts/kubeflow-pipelines.sh <command> [--yes]

Commands:
  install    Install Kubeflow Pipelines from deploy/platform/kubeflow-pipelines and wait until
             it is ready. Safe to run again: it re-applies the same files.
  status     Show deployments, volume claims and pods that are not ready
  ui         Forward the web UI to http://localhost:${UI_PORT} until you press Ctrl+C
             (set UI_PORT to use another port)
  uninstall  Remove Kubeflow Pipelines, its namespace and its resource types (asks first;
             --yes skips the question). Run history and files stay on the data volume and
             come back with the next install.

Create the cluster first with: scripts/cluster.sh create
EOF
}

die() {
  echo "error: $*" >&2
  exit 1
}

kctl() {
  kubectl --context "${KUBE_CONTEXT}" "$@"
}

require_tools() {
  local tool
  # git: kubectl downloads the upstream Kubeflow manifests from GitHub with it.
  for tool in kubectl git; do
    command -v "${tool}" >/dev/null 2>&1 || die "${tool} is not on the PATH"
  done
}

require_cluster() {
  kctl get nodes >/dev/null 2>&1 ||
    die "cannot reach the cluster '${KUBE_CONTEXT}'. Create or start it with scripts/cluster.sh"
}

cmd_install() {
  # Without the class the claims stay Pending and the pods never start, with no clear error.
  kctl get storageclass "${STORAGE_CLASS}" >/dev/null 2>&1 ||
    die "storage class '${STORAGE_CLASS}' is missing. Create the cluster with scripts/cluster.sh create"

  # Upstream's order: the namespace and resource types must exist before the rest is applied.
  kctl apply -k "${MANIFESTS}/cluster-scoped"
  kctl wait --for condition=established --timeout=60s crd --all
  kctl apply -k "${MANIFESTS}/namespaced"

  echo
  echo "Waiting for Kubeflow Pipelines to start. On a new cluster this takes 10 to 15 minutes"
  echo "while images download. Watch progress from another terminal with:"
  echo "  scripts/kubeflow-pipelines.sh status"
  kctl wait --for=condition=Available deployment --all -n "${NAMESPACE}" --timeout="${READY_TIMEOUT}"

  echo
  echo "Kubeflow Pipelines is ready. Open the UI with: scripts/kubeflow-pipelines.sh ui"
}

cmd_status() {
  echo "== Deployments =="
  kctl get deployments -n "${NAMESPACE}"

  echo
  echo "== Volume claims =="
  kctl get pvc -n "${NAMESPACE}"

  echo
  echo "== Pods that are not Running or Completed =="
  kctl get pods -n "${NAMESPACE}" --field-selector=status.phase!=Running,status.phase!=Succeeded
}

cmd_ui() {
  echo "Kubeflow Pipelines UI: http://localhost:${UI_PORT}  (Ctrl+C to stop)"
  kctl port-forward -n "${NAMESPACE}" svc/ml-pipeline-ui "${UI_PORT}:80"
}

# The claims use a class that keeps data, so deleting them leaves their volume records behind
# as "Released". Deleting a record does not touch its folder, and the next install makes a
# new record for the same folder.
delete_released_volumes() {
  local -a volumes=()
  local volume
  while IFS= read -r volume; do
    [[ -z "${volume}" ]] || volumes+=("${volume}")
  done < <(kctl get pv -o jsonpath="{range .items[?(@.spec.claimRef.namespace==\"${NAMESPACE}\")]}{.metadata.name}{\"\\n\"}{end}")

  if [[ ${#volumes[@]} -gt 0 ]]; then
    kctl delete pv "${volumes[@]}"
  fi
}

cmd_uninstall() {
  local assume_yes="${1:-}"
  if [[ "${assume_yes}" != "--yes" ]]; then
    local answer
    read -r -p "Uninstall Kubeflow Pipelines from '${KUBE_CONTEXT}'? Its stored data is kept. [y/N] " answer
    [[ "${answer}" == "y" || "${answer}" == "Y" ]] || die "cancelled"
  fi

  # The reverse of install. --ignore-not-found lets an interrupted uninstall be run again.
  kctl delete -k "${MANIFESTS}/namespaced" --ignore-not-found
  kctl delete mutatingwebhookconfiguration "${CACHE_WEBHOOK}" --ignore-not-found
  delete_released_volumes
  kctl delete -k "${MANIFESTS}/cluster-scoped" --ignore-not-found

  echo
  echo "Uninstalled. Run history and files are still on the data volume and come back with:"
  echo "  scripts/kubeflow-pipelines.sh install"
}

main() {
  local command="${1:-}"
  case "${command}" in
    install | status | ui | uninstall)
      require_tools
      require_cluster
      shift
      "cmd_${command}" "$@"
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
