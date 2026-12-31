#!/usr/bin/env bash
# Install, check, reach and remove the cluster's networking layer: cert-manager (certificates)
# and Envoy Gateway with one shared gateway (the entry point into the cluster).
# cert-manager is installed by Argo CD (deploy/apps/cert-manager.yaml); this script waits for
# it and installs the rest.
# Tools that need the layer, such as KServe, are installed after it by their own scripts.
# Usage: scripts/networking.sh <install|status|forward|uninstall> [--yes]
set -euo pipefail

# The cluster that scripts/cluster.sh creates. Every kubectl call names it, so a different
# current context cannot send this install to another cluster.
readonly KUBE_CONTEXT="kind-dawnline"
readonly CERT_MANAGER_NAMESPACE="cert-manager"
# Must match metadata in deploy/apps/cert-manager.yaml.
readonly ARGOCD_NAMESPACE="argocd"
readonly CERT_MANAGER_APPLICATION="cert-manager"
# Argo CD reads Git every 2 to 3 minutes, so a new application can take that long to appear.
readonly APPLICATION_APPEAR_SECONDS=300
# Both must match metadata in deploy/platform/envoy-gateway/gateway/gateway.yaml.
readonly GATEWAY_NAMESPACE="envoy-gateway-system"
readonly GATEWAY_NAME="platform-gateway"
# The labels Envoy Gateway puts on the proxy Deployment and Service it creates for a Gateway.
readonly PROXY_SELECTOR="gateway.envoyproxy.io/owning-gateway-namespace=${GATEWAY_NAMESPACE},gateway.envoyproxy.io/owning-gateway-name=${GATEWAY_NAME}"
# A new cluster has no images cached.
readonly READY_TIMEOUT="600s"
readonly CRD_ESTABLISH_TIMEOUT="60s"
readonly PROXY_REMOVAL_TIMEOUT="120s"
# 8081, not 8080: scripts/kubeflow-pipelines.sh ui uses 8080 and both are often open together.
readonly FORWARD_PORT="${FORWARD_PORT:-8081}"
# Namespaces of the tools that depend on this layer. Uninstall refuses while one exists.
readonly DEPENDENT_NAMESPACES="kserve"

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
readonly REPO_ROOT
readonly MANIFESTS="${REPO_ROOT}/deploy/platform"

usage() {
  cat <<EOF
Usage: scripts/networking.sh <command> [--yes]

Commands:
  install    Wait for cert-manager, which Argo CD installs, then install Envoy Gateway and
             the shared gateway from deploy/platform and wait until each is ready. Safe
             to run again.
  status     Show both tools' deployments, the gateway, the routes attached to it and pods
             that are not ready
  forward    Forward the gateway to http://localhost:${FORWARD_PORT} until you press Ctrl+C
             (set FORWARD_PORT to use another port)
  uninstall  Remove the gateway and Envoy Gateway (asks first; --yes skips the question).
             Refuses while a tool that depends on them is installed. cert-manager stays:
             Argo CD manages it and would install it again.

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
  command -v kubectl >/dev/null 2>&1 || die "kubectl is not on the PATH"
}

require_cluster() {
  kctl get nodes >/dev/null 2>&1 ||
    die "cannot reach the cluster '${KUBE_CONTEXT}'. Create or start it with scripts/cluster.sh"
}

wait_for_deployments() {
  kctl wait --for=condition=Available deployment --all -n "$1" --timeout="${READY_TIMEOUT}"
}

# Waits, and does not fail at once: on a new cluster Argo CD is still downloading
# cert-manager's images when this script is run.
wait_for_cert_manager() {
  local application="application.argoproj.io/${CERT_MANAGER_APPLICATION}"
  local deadline=$((SECONDS + APPLICATION_APPEAR_SECONDS))
  until kctl get "${application}" -n "${ARGOCD_NAMESPACE}" >/dev/null 2>&1; do
    ((SECONDS < deadline)) ||
      die "Argo CD has no application '${CERT_MANAGER_APPLICATION}'. Check that" \
        "scripts/cluster.sh create finished and that deploy/apps is pushed to the branch it reads"
    sleep 5
  done
  # Healthy means every object of the application is ready, not only that it was applied.
  kctl wait --for=jsonpath='{.status.health.status}'=Healthy "${application}" \
    -n "${ARGOCD_NAMESPACE}" --timeout="${READY_TIMEOUT}"
  wait_for_deployments "${CERT_MANAGER_NAMESPACE}"
}

cmd_install() {
  echo "== 1 of 2: cert-manager (installed by Argo CD) =="
  wait_for_cert_manager

  echo
  echo "== 2 of 2: Envoy Gateway and the shared gateway =="
  # --server-side: the Gateway API CRDs are too large for a normal apply.
  kctl apply --server-side -k "${MANIFESTS}/envoy-gateway/controller"
  kctl wait --for condition=established --timeout="${CRD_ESTABLISH_TIMEOUT}" crd --all
  wait_for_deployments "${GATEWAY_NAMESPACE}"
  kctl apply -k "${MANIFESTS}/envoy-gateway/gateway"
  # scripts/kserve.sh install checks this same condition before it starts.
  kctl wait --for=condition=Programmed "gateway/${GATEWAY_NAME}" -n "${GATEWAY_NAMESPACE}" \
    --timeout="${READY_TIMEOUT}"

  echo
  echo "Networking is ready. Tools that need it can be installed now, for example:"
  echo "  scripts/kserve.sh install"
}

cmd_status() {
  if ! kctl get namespace "${GATEWAY_NAMESPACE}" >/dev/null 2>&1; then
    echo "Networking is not installed. Install it with: scripts/networking.sh install"
    return
  fi

  local namespace
  for namespace in "${CERT_MANAGER_NAMESPACE}" "${GATEWAY_NAMESPACE}"; do
    echo "== Deployments in ${namespace} =="
    kctl get deployments -n "${namespace}"
    echo
  done

  echo "== Gateway =="
  kctl get gateway -n "${GATEWAY_NAMESPACE}"

  echo
  echo "== Routes attached to it, all namespaces =="
  kctl get httproutes --all-namespaces

  for namespace in "${CERT_MANAGER_NAMESPACE}" "${GATEWAY_NAMESPACE}"; do
    echo
    echo "== Pods in ${namespace} that are not Running or Completed =="
    kctl get pods -n "${namespace}" --field-selector=status.phase!=Running,status.phase!=Succeeded
  done
}

cmd_forward() {
  local service
  service="$(kctl get service -n "${GATEWAY_NAMESPACE}" -l "${PROXY_SELECTOR}" \
    -o jsonpath='{.items[0].metadata.name}' 2>/dev/null || true)"
  [[ -n "${service}" ]] ||
    die "the gateway's Service was not found. Install networking with: scripts/networking.sh install"

  echo "Gateway: http://localhost:${FORWARD_PORT}  (Ctrl+C to stop)"
  echo "The gateway picks the destination by host name, so send each request with the"
  echo "destination's host in the Host header. scripts/networking.sh status lists the routes."
  kctl port-forward -n "${GATEWAY_NAMESPACE}" "service/${service}" "${FORWARD_PORT}:80"
}

# --ignore-not-found covers a missing object but not a missing resource type, which is what
# a second run meets once the CRDs are gone. So a failed delete is reported, not fatal.
delete_manifests() {
  kctl delete -k "$1" --ignore-not-found ||
    echo "warning: could not delete everything in $1 (fine if it was already removed)" >&2
}

cmd_uninstall() {
  # A tool left running without this layer breaks slowly and confusingly: its routes lead
  # nowhere and its certificates stop being renewed.
  local namespace
  for namespace in ${DEPENDENT_NAMESPACES}; do
    if kctl get namespace "${namespace}" >/dev/null 2>&1; then
      die "'${namespace}' is still installed and depends on networking. Uninstall it first: scripts/${namespace}.sh uninstall"
    fi
  done

  local assume_yes="${1:-}"
  if [[ "${assume_yes}" != "--yes" ]]; then
    local answer
    read -r -p "Uninstall the gateway and Envoy Gateway from '${KUBE_CONTEXT}'? [y/N] " answer
    [[ "${answer}" == "y" || "${answer}" == "Y" ]] || die "cancelled"
  fi

  delete_manifests "${MANIFESTS}/envoy-gateway/gateway"
  # Envoy Gateway removes the proxy it made for the Gateway. Wait for that, so the proxy is
  # not left behind when its controller is deleted below.
  kctl wait --for=delete deployment -l "${PROXY_SELECTOR}" -n "${GATEWAY_NAMESPACE}" \
    --timeout="${PROXY_REMOVAL_TIMEOUT}" ||
    echo "warning: the gateway's proxy was still there after ${PROXY_REMOVAL_TIMEOUT}" >&2
  delete_manifests "${MANIFESTS}/envoy-gateway/controller"

  echo
  echo "Uninstalled the gateway and Envoy Gateway. cert-manager is managed by Argo CD and stays."
}

main() {
  local command="${1:-}"
  case "${command}" in
    install | status | forward | uninstall)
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
