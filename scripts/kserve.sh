#!/usr/bin/env bash
# Install, check and remove KServe on the local kind cluster.
# KServe depends on the networking layer, which scripts/networking.sh installs first.
# Usage: scripts/kserve.sh <install|status|uninstall> [--yes]
set -euo pipefail

# The cluster that scripts/cluster.sh creates. Every kubectl call names it, so a different
# current context cannot send this install to another cluster.
readonly KUBE_CONTEXT="kind-dawnline"
readonly KSERVE_NAMESPACE="kserve"
readonly CERT_MANAGER_NAMESPACE="cert-manager"
# The shared gateway; both must match deploy/platform/envoy-gateway/gateway/gateway.yaml.
readonly GATEWAY_NAMESPACE="envoy-gateway-system"
readonly GATEWAY_NAME="platform-gateway"
# A new cluster has no images cached.
readonly READY_TIMEOUT="600s"
# One second turns "kubectl wait" into a check: networking must already be ready, and this
# script must not sit waiting for it to become ready.
readonly CHECK_TIMEOUT="1s"
readonly APPLY_ATTEMPTS=6
readonly APPLY_RETRY_SECONDS=10
readonly MODEL_REMOVAL_TIMEOUT="180s"

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
readonly REPO_ROOT
readonly MANIFESTS="${REPO_ROOT}/deploy/platform/kserve"

usage() {
  cat <<EOF
Usage: scripts/kserve.sh <command> [--yes]

Commands:
  install    Install KServe from deploy/platform/kserve and wait until it is ready. Stops
             before changing anything if the networking layer is missing or not ready.
             Safe to run again.
  status     Show KServe's deployment, served models and pods that are not ready
  uninstall  Remove KServe and every served model with it (asks first; --yes skips the
             question). The networking layer is left in place.

Install the networking layer first with: scripts/networking.sh install
Served models are reached through its gateway: scripts/networking.sh forward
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
  command -v kubectl >/dev/null 2>&1 || die "kubectl is not on the PATH"
}

require_cluster() {
  kctl get nodes >/dev/null 2>&1 ||
    die "cannot reach the cluster '${KUBE_CONTEXT}'. Create or start it with scripts/cluster.sh"
}

# KServe must not start without the layer below it: without cert-manager its controller never
# gets a webhook certificate and hangs, and without the gateway its models have no way in.
# Ready is checked, not only present, so a half-finished networking install also stops here.
require_networking() {
  local hint="Install it with scripts/networking.sh install, or see scripts/networking.sh status"

  kctl wait --for=condition=Available deployment --all -n "${CERT_MANAGER_NAMESPACE}" \
    --timeout="${CHECK_TIMEOUT}" >/dev/null 2>&1 ||
    die "cert-manager is not installed or not ready. ${hint}"

  kctl wait --for=condition=Programmed "gateway/${GATEWAY_NAME}" -n "${GATEWAY_NAMESPACE}" \
    --timeout="${CHECK_TIMEOUT}" >/dev/null 2>&1 ||
    die "the gateway '${GATEWAY_NAME}' is not installed or not ready. ${hint}"
}

# Both applies below pass through a webhook that rejects the request if it cannot be reached:
# cert-manager's checks the Issuer and Certificates in step 1, KServe's the runtimes in step 2.
# A webhook answers only once its certificate is in place, which can come after its
# Deployment reports ready.
apply_with_retry() {
  local attempt
  for ((attempt = 1; attempt <= APPLY_ATTEMPTS; attempt++)); do
    if kctl apply "$@"; then
      return 0
    fi
    echo "apply failed (attempt ${attempt} of ${APPLY_ATTEMPTS}); trying again in ${APPLY_RETRY_SECONDS}s" >&2
    sleep "${APPLY_RETRY_SECONDS}"
  done
  die "kubectl apply $* kept failing"
}

cmd_install() {
  require_networking

  # --server-side: the InferenceService CRD is too large for a normal apply.
  apply_with_retry --server-side -k "${MANIFESTS}/controller"
  kctl wait --for=condition=Available deployment --all -n "${KSERVE_NAMESPACE}" \
    --timeout="${READY_TIMEOUT}"
  apply_with_retry --server-side -k "${MANIFESTS}/runtimes"

  echo
  echo "KServe is ready. Check it with: scripts/kserve.sh status"
}

cmd_status() {
  if ! kctl get namespace "${KSERVE_NAMESPACE}" >/dev/null 2>&1; then
    echo "KServe is not installed. Install it with: scripts/kserve.sh install"
    return
  fi

  echo "== Deployments in ${KSERVE_NAMESPACE} =="
  kctl get deployments -n "${KSERVE_NAMESPACE}"

  echo
  echo "== Served models (InferenceServices), all namespaces =="
  kctl get inferenceservices --all-namespaces

  echo
  echo "== Pods in ${KSERVE_NAMESPACE} that are not Running or Completed =="
  kctl get pods -n "${KSERVE_NAMESPACE}" --field-selector=status.phase!=Running,status.phase!=Succeeded
}

# --ignore-not-found covers a missing object but not a missing resource type, which is what
# a second run meets once the CRDs are gone. So a failed delete is reported, not fatal.
delete_manifests() {
  kctl delete -k "$1" --ignore-not-found ||
    echo "warning: could not delete everything in $1 (fine if it was already removed)" >&2
}

cmd_uninstall() {
  local assume_yes="${1:-}"
  if [[ "${assume_yes}" != "--yes" ]]; then
    local answer
    read -r -p "Uninstall KServe from '${KUBE_CONTEXT}'? Every served model is deleted too. [y/N] " answer
    [[ "${answer}" == "y" || "${answer}" == "Y" ]] || die "cancelled"
  fi

  # Models first, while KServe's controller still runs: it must release each model before
  # Kubernetes lets it go, and without it the deletes below would hang.
  if kctl get crd inferenceservices.serving.kserve.io >/dev/null 2>&1; then
    kctl delete inferenceservices --all --all-namespaces --timeout="${MODEL_REMOVAL_TIMEOUT}"
  fi

  delete_manifests "${MANIFESTS}/runtimes"
  delete_manifests "${MANIFESTS}/controller"

  echo
  echo "Uninstalled KServe. The networking layer is still installed; remove it with:"
  echo "  scripts/networking.sh uninstall"
}

main() {
  local command="${1:-}"
  case "${command}" in
    install | status | uninstall)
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
