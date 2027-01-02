#!/usr/bin/env bash
# Wait for and check the shared data services on the local kind cluster: SeaweedFS (object
# storage), PostgreSQL, and External Secrets, which creates their keys and passwords.
# Argo CD installs all three from deploy/apps; nothing is installed from here.
# Usage: scripts/storage.sh <wait|status|ui>
set -euo pipefail

# The cluster that scripts/cluster.sh creates. Every kubectl call names it, so a different
# current context cannot send a command to another cluster.
readonly KUBE_CONTEXT="kind-dawnline"
readonly ARGOCD_NAMESPACE="argocd"
# These must match metadata and the destination namespace in the files of the same names in
# deploy/apps. External Secrets comes first: the other two wait for it.
readonly APPLICATIONS="external-secrets seaweedfs postgresql"
readonly STORAGE_NAMESPACE="storage"
# Named by the SeaweedFS chart: the application's name, then "-all-in-one".
readonly SEAWEEDFS="seaweedfs-all-in-one"
# The chart's default port for the filer, which has the file browser.
readonly FILER_PORT=8888
# The StatefulSet in deploy/platform/postgresql/postgresql.yaml.
readonly POSTGRESQL="postgresql"
readonly UI_PORT="${UI_PORT:-8888}"
# Argo CD creates the seaweedfs and postgresql applications only once cert-manager, Envoy
# Gateway and External Secrets are healthy, which on a new cluster means after their images
# are downloaded.
readonly APPLICATION_APPEAR_SECONDS=900
# A new cluster has no images cached.
readonly READY_TIMEOUT="600s"

usage() {
  cat <<USAGE
Usage: scripts/storage.sh <command>

Commands:
  wait       Wait until Argo CD has installed External Secrets, SeaweedFS and PostgreSQL
             and all three are ready. Changes nothing, so it is safe to run at any time.
  status     Show Argo CD's applications, the pods and volume claims, the keys and
             passwords, SeaweedFS's buckets and PostgreSQL's databases
  ui         Forward SeaweedFS's file browser to http://localhost:${UI_PORT} until you press
             Ctrl+C (set UI_PORT to use another port)

Argo CD installs all three after: scripts/cluster.sh create
To remove SeaweedFS or PostgreSQL, remove its file in deploy/apps and push; Argo CD
uninstalls it. The stored files and databases stay on the laptop: see "Data that survives a
rebuild" in the README.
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

wait_for_application() {
  local name="$1"
  local application="application.argoproj.io/${name}"
  local deadline=$((SECONDS + APPLICATION_APPEAR_SECONDS))
  until kctl get "${application}" -n "${ARGOCD_NAMESPACE}" >/dev/null 2>&1; do
    ((SECONDS < deadline)) ||
      die "Argo CD has no application '${name}'. It is created once the tools before it are" \
        "healthy; see scripts/cluster.sh info"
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
    wait_for_application "${application}"
  done

  echo
  echo "Shared storage is ready. Check it with: scripts/storage.sh status"
}

cmd_status() {
  local application
  echo "== Argo CD applications =="
  for application in ${APPLICATIONS}; do
    kctl get "application.argoproj.io/${application}" -n "${ARGOCD_NAMESPACE}" ||
      echo "Argo CD has not created '${application}' yet; it waits for the tools before it."
  done

  if ! kctl get namespace "${STORAGE_NAMESPACE}" >/dev/null 2>&1; then
    echo
    echo "Nothing is installed yet. Wait for Argo CD with: scripts/storage.sh wait"
    return
  fi

  echo
  echo "== Pods in ${STORAGE_NAMESPACE} =="
  kctl get pods -n "${STORAGE_NAMESPACE}"

  echo
  echo "== Volume claims in ${STORAGE_NAMESPACE} =="
  kctl get persistentvolumeclaims -n "${STORAGE_NAMESPACE}"

  echo
  echo "== Keys and passwords made by External Secrets, and their copies in other namespaces =="
  kctl get externalsecrets.external-secrets.io --all-namespaces

  echo
  echo "== Buckets =="
  kctl exec -n "${STORAGE_NAMESPACE}" "deployment/${SEAWEEDFS}" -- \
    sh -c "echo s3.bucket.list | weed shell" ||
    echo "SeaweedFS is not answering yet."

  echo
  echo "== Databases =="
  kctl exec -n "${STORAGE_NAMESPACE}" "statefulset/${POSTGRESQL}" -- \
    psql --username=postgres --command="SELECT datname AS database, \
      pg_get_userbyid(datdba) AS owner, pg_size_pretty(pg_database_size(datname)) AS size \
      FROM pg_database WHERE NOT datistemplate ORDER BY datname" ||
    echo "PostgreSQL is not answering yet."
}

cmd_ui() {
  echo "SeaweedFS file browser: http://localhost:${UI_PORT}  (Ctrl+C to stop)"
  echo "The buckets are under /buckets."
  kctl port-forward -n "${STORAGE_NAMESPACE}" "svc/${SEAWEEDFS}" "${UI_PORT}:${FILER_PORT}"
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
