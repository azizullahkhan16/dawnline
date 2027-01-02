#!/usr/bin/env bash
# Wait for, check and reach the cluster's networking layer: cert-manager (certificates) and
# Envoy Gateway with one shared gateway (the entry point into the cluster).
# Argo CD installs the layer from deploy/apps; nothing is installed from here.
# Argo CD holds back the tools that need the layer, such as KServe, until it is healthy.
# Usage: scripts/networking.sh <wait|status|forward>
set -euo pipefail

# The cluster that scripts/cluster.sh creates. Every kubectl call names it, so a different
# current context cannot send a command to another cluster.
readonly KUBE_CONTEXT="kind-dawnline"
readonly CERT_MANAGER_NAMESPACE="cert-manager"
# Both must match metadata in deploy/platform/envoy-gateway/gateway/gateway.yaml.
readonly GATEWAY_NAMESPACE="envoy-gateway-system"
readonly GATEWAY_NAME="platform-gateway"
# The labels Envoy Gateway puts on the proxy Deployment and Service it creates for a Gateway.
readonly PROXY_SELECTOR="gateway.envoyproxy.io/owning-gateway-namespace=${GATEWAY_NAMESPACE},gateway.envoyproxy.io/owning-gateway-name=${GATEWAY_NAME}"
# Must match metadata in deploy/apps/cert-manager.yaml and deploy/apps/envoy-gateway.yaml.
readonly ARGOCD_NAMESPACE="argocd"
readonly APPLICATIONS="cert-manager envoy-gateway"
# Argo CD reads Git every 2 to 3 minutes, so a new application can take that long to appear.
readonly APPLICATION_APPEAR_SECONDS=300
# A new cluster has no images cached.
readonly READY_TIMEOUT="600s"
# 8081, not 8080: scripts/kubeflow-pipelines.sh ui uses 8080 and both are often open together.
readonly FORWARD_PORT="${FORWARD_PORT:-8081}"

usage() {
  cat <<USAGE
Usage: scripts/networking.sh <command>

Commands:
  wait       Wait until Argo CD has installed cert-manager, Envoy Gateway and the shared
             gateway, and each is ready. Changes nothing, so it is safe to run at any time.
  status     Show Argo CD's applications, both tools' deployments, the gateway, the routes
             attached to it and pods that are not ready
  forward    Forward the gateway to http://localhost:${FORWARD_PORT} until you press Ctrl+C
             (set FORWARD_PORT to use another port), and list the addresses on it. The
             dashboards open in a browser under their own names, such as
             http://mlflow.localhost:${FORWARD_PORT}

Argo CD installs the layer after: scripts/cluster.sh create
To remove a part of it, remove its file from deploy/apps and push; Argo CD uninstalls it.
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

# Waits, and does not fail at once: on a new cluster Argo CD is still downloading images when
# this script is run.
wait_for_application() {
  local application="application.argoproj.io/$1"
  local deadline=$((SECONDS + APPLICATION_APPEAR_SECONDS))
  until kctl get "${application}" -n "${ARGOCD_NAMESPACE}" >/dev/null 2>&1; do
    ((SECONDS < deadline)) ||
      die "Argo CD has no application '$1'. Check that scripts/cluster.sh create finished" \
        "and that deploy/apps is pushed to the branch Argo CD reads"
    sleep 5
  done
  # Synced means every object was applied; Healthy means every applied object is ready.
  kctl wait --for=jsonpath='{.status.sync.status}'=Synced "${application}" \
    -n "${ARGOCD_NAMESPACE}" --timeout="${READY_TIMEOUT}"
  kctl wait --for=jsonpath='{.status.health.status}'=Healthy "${application}" \
    -n "${ARGOCD_NAMESPACE}" --timeout="${READY_TIMEOUT}"
}

cmd_wait() {
  local application
  for application in ${APPLICATIONS}; do
    echo "== Argo CD application: ${application} =="
    wait_for_application "${application}"
  done
  kctl wait --for=condition=Programmed "gateway/${GATEWAY_NAME}" -n "${GATEWAY_NAMESPACE}" \
    --timeout="${READY_TIMEOUT}"

  echo
  echo "Networking is ready. Argo CD installs KServe next; wait for it with:"
  echo "  scripts/kserve.sh wait"
}

cmd_status() {
  echo "== Argo CD applications =="
  kctl get applications.argoproj.io -n "${ARGOCD_NAMESPACE}" ||
    echo "Argo CD is not installed. Create the cluster with: scripts/cluster.sh create"

  if ! kctl get namespace "${GATEWAY_NAMESPACE}" >/dev/null 2>&1; then
    echo
    echo "Networking is not installed yet. Wait for Argo CD with: scripts/networking.sh wait"
    return
  fi

  local namespace
  for namespace in "${CERT_MANAGER_NAMESPACE}" "${GATEWAY_NAMESPACE}"; do
    echo
    echo "== Deployments in ${namespace} =="
    kctl get deployments -n "${namespace}"
  done

  echo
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
    die "the gateway's Service was not found. Wait for networking with: scripts/networking.sh wait"

  echo "Gateway: http://localhost:${FORWARD_PORT}  (Ctrl+C to stop)"
  echo "The gateway picks the destination by host name. Addresses on it now:"
  kctl get httproutes.gateway.networking.k8s.io --all-namespaces \
    -o jsonpath='{range .items[*]}{range .spec.hostnames[*]}{@}{"\n"}{end}{end}' |
    sort -u | sed "s|.*|  http://&:${FORWARD_PORT}|"
  echo "A name ending in .localhost opens in a browser. Any other is reached at"
  echo "http://localhost:${FORWARD_PORT} with that name in the Host header."
  kctl port-forward -n "${GATEWAY_NAMESPACE}" "service/${service}" "${FORWARD_PORT}:80"
}

main() {
  local command="${1:-}"
  case "${command}" in
    wait | status | forward)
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
