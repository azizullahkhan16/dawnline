#!/usr/bin/env bash
# Manage the local kind cluster for Dawnline.
# Usage: scripts/cluster.sh <create|delete|stop|start|info> [--yes]
set -euo pipefail

readonly CLUSTER_NAME="dawnline"
readonly KUBE_CONTEXT="kind-${CLUSTER_NAME}"
# kind labels every node container with these keys (kind v0.33.0, providers/docker/constants.go).
readonly CLUSTER_LABEL="io.x-k8s.kind.cluster=${CLUSTER_NAME}"
readonly ROLE_LABEL_KEY="io.x-k8s.kind.role"
readonly READY_TIMEOUT="180s"
readonly API_TIMEOUT_SECONDS=120

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
readonly REPO_ROOT
readonly CONFIG_FILE="${REPO_ROOT}/infra/kind/cluster.yaml"
readonly STORAGE_CLASS_FILE="${REPO_ROOT}/infra/kind/storage-class.yaml"

# Both must match the worker's extraMounts entry in infra/kind/cluster.yaml.
readonly DATA_VOLUME="${CLUSTER_NAME}-data"
readonly NODE_DATA_DIR="/var/local-path-provisioner"

usage() {
  cat <<EOF
Usage: scripts/cluster.sh <command> [--yes]

Commands:
  create   Create the cluster from infra/kind/cluster.yaml, reusing the data volume if it exists
  delete   Delete the cluster but keep the data volume (asks first; --yes skips the question)
  stop     Stop the node containers to free memory; the cluster's state is kept
  start    Start a stopped cluster again
  info     Show node containers, Kubernetes nodes, unhealthy pods, memory use and stored data

Data in "retained" volume claims lives on the Docker volume '${DATA_VOLUME}' and survives
delete. To erase it, delete the cluster and then run: docker volume rm ${DATA_VOLUME}
EOF
}

die() {
  echo "error: $*" >&2
  exit 1
}

require_tools() {
  local tool
  for tool in docker kind kubectl; do
    command -v "${tool}" >/dev/null 2>&1 || die "${tool} is not on the PATH"
  done
}

cluster_exists() {
  kind get clusters 2>/dev/null | grep -qx "${CLUSTER_NAME}"
}

# Prints node container names, one per line. Arguments are extra `docker ps` flags.
node_containers() {
  docker ps --filter "label=${CLUSTER_LABEL}" --format '{{.Names}}' "$@"
}

# Reads lines from standard input into the array named by $1. Stands in for mapfile, which
# needs Bash 4; macOS ships Bash 3.2.
read_lines() {
  # read reports failure at end of input even when it filled the array, hence "|| true".
  IFS=$'\n' read -r -d '' -a "$1" || true
}

# For a few seconds after a restart the API server rejects requests, even from the admin
# user (seen as "Forbidden ... cannot list resource nodes"), so poll before waiting on nodes.
wait_until_ready() {
  local deadline=$((SECONDS + API_TIMEOUT_SECONDS))
  until kubectl --context "${KUBE_CONTEXT}" get nodes >/dev/null 2>&1; do
    ((SECONDS < deadline)) || die "the API server did not answer within ${API_TIMEOUT_SECONDS}s"
    sleep 2
  done
  kubectl --context "${KUBE_CONTEXT}" wait --for=condition=Ready nodes --all --timeout="${READY_TIMEOUT}"
}

cmd_create() {
  if cluster_exists; then
    echo "Cluster '${CLUSTER_NAME}' already exists."
    return
  fi
  # Safe to repeat: when the name is taken, Docker reuses the volume and its data.
  docker volume create "${DATA_VOLUME}" >/dev/null
  kind create cluster --name "${CLUSTER_NAME}" --config "${CONFIG_FILE}"
  wait_until_ready
  kubectl --context "${KUBE_CONTEXT}" apply -f "${STORAGE_CLASS_FILE}"
  cmd_info
}

cmd_delete() {
  local assume_yes="${1:-}"
  cluster_exists || die "cluster '${CLUSTER_NAME}' does not exist"
  if [[ "${assume_yes}" != "--yes" ]]; then
    local answer
    read -r -p "Delete cluster '${CLUSTER_NAME}'? The data volume '${DATA_VOLUME}' is kept. [y/N] " answer
    [[ "${answer}" == "y" || "${answer}" == "Y" ]] || die "cancelled"
  fi
  kind delete cluster --name "${CLUSTER_NAME}"
  echo "Kept data volume '${DATA_VOLUME}'. To erase it: docker volume rm ${DATA_VOLUME}"
}

# kind has no stop command. Stopping the containers works because kind starts them with a
# restart policy that leaves a container down after `docker stop` (kind v0.33.0, provision.go).
cmd_stop() {
  local -a running
  read_lines running < <(node_containers)
  [[ ${#running[@]} -gt 0 ]] || die "no running node containers for '${CLUSTER_NAME}'"
  docker stop "${running[@]}"
}

cmd_start() {
  local -a control_planes workers
  read_lines control_planes < <(node_containers --all --filter "label=${ROLE_LABEL_KEY}=control-plane")
  read_lines workers < <(node_containers --all --filter "label=${ROLE_LABEL_KEY}=worker")
  [[ ${#control_planes[@]} -gt 0 ]] || die "cluster '${CLUSTER_NAME}' does not exist"

  # Control plane first: workers can only rejoin once the API server is back.
  docker start "${control_planes[@]}"
  if [[ ${#workers[@]} -gt 0 ]]; then
    docker start "${workers[@]}"
  fi
  wait_until_ready
}

cmd_info() {
  if ! cluster_exists; then
    echo "Cluster '${CLUSTER_NAME}' does not exist. Create it with: scripts/cluster.sh create"
    return
  fi

  echo "== Node containers =="
  docker ps --all --filter "label=${CLUSTER_LABEL}" --format 'table {{.Names}}\t{{.Status}}'

  local -a running
  read_lines running < <(node_containers)
  if [[ ${#running[@]} -eq 0 ]]; then
    echo
    echo "The cluster is stopped. Start it with: scripts/cluster.sh start"
    return
  fi

  echo
  echo "== Kubernetes nodes =="
  kubectl --context "${KUBE_CONTEXT}" get nodes -o wide

  echo
  echo "== Pods that are not Running or Completed =="
  kubectl --context "${KUBE_CONTEXT}" get pods --all-namespaces \
    --field-selector=status.phase!=Running,status.phase!=Succeeded

  echo
  echo "== Memory and CPU per node container =="
  docker stats --no-stream --format 'table {{.Name}}\t{{.MemUsage}}\t{{.CPUPerc}}' "${running[@]}"

  local -a workers
  read_lines workers < <(node_containers --filter "label=${ROLE_LABEL_KEY}=worker")
  if [[ ${#workers[@]} -gt 0 ]]; then
    echo
    echo "== Data stored on volume '${DATA_VOLUME}' =="
    # Git Bash on Windows rewrites arguments that look like Unix paths into Windows paths,
    # which would break the path inside the container. This variable turns that off.
    MSYS_NO_PATHCONV=1 docker exec "${workers[0]}" du -sh "${NODE_DATA_DIR}"
  fi
}

main() {
  local command="${1:-}"
  case "${command}" in
    create | delete | stop | start | info)
      require_tools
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
