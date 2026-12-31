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
# The three Terraform folders, in the order they are applied.
readonly STORAGE_TERRAFORM_DIR="${REPO_ROOT}/infra/terraform/storage"
readonly CLUSTER_TERRAFORM_DIR="${REPO_ROOT}/infra/terraform/cluster"
readonly BOOTSTRAP_TERRAFORM_DIR="${REPO_ROOT}/infra/terraform/bootstrap"
readonly VOLUME_RESOURCE="docker_volume.data"
readonly CLUSTER_RESOURCE="kind_cluster.this"

readonly DATA_VOLUME="${CLUSTER_NAME}-data"
# Must match the workers' extra_mounts in infra/terraform/cluster/main.tf.
readonly NODE_DATA_DIR="/var/local-path-provisioner"

usage() {
  cat <<EOF
Usage: scripts/cluster.sh <command> [--yes]

Commands:
  create   Create the data volume, the cluster, the "retained" storage class and Argo CD
           with Terraform (infra/terraform). An existing data volume is reused. Safe to
           repeat: it only adds what is missing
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
  for tool in docker kubectl terraform; do
    command -v "${tool}" >/dev/null 2>&1 || die "${tool} is not on the PATH"
  done
}

# Prints node container names, one per line. Arguments are extra `docker ps` flags.
node_containers() {
  docker ps --filter "label=${CLUSTER_LABEL}" --format '{{.Names}}' "$@"
}

cluster_exists() {
  [[ -n "$(node_containers --all)" ]]
}

# Runs terraform in the folder $1 with the remaining arguments. The names are passed in so
# that this script and Terraform cannot disagree; a folder ignores a variable it does not have.
terraform_in() {
  TF_IN_AUTOMATION=1 TF_VAR_cluster_name="${CLUSTER_NAME}" TF_VAR_kube_context="${KUBE_CONTEXT}" \
    TF_VAR_volume_name="${DATA_VOLUME}" terraform -chdir="$1" "${@:2}"
}

# Both Terraform folders write to and read ~/.kube/config unless told otherwise, and the Helm
# provider does not read KUBECONFIG itself (its docs). So when KUBECONFIG is set it is passed
# on, and kubectl and Terraform use the same file.
pass_kubeconfig_to_terraform() {
  [[ -n "${KUBECONFIG:-}" ]] || return 0
  [[ -f "${KUBECONFIG}" ]] || die "KUBECONFIG must name one existing file, not a list: ${KUBECONFIG}"
  export TF_VAR_kubeconfig_path="${KUBECONFIG}"
}

# True when the Terraform state in folder $1 holds the resource $2.
in_terraform_state() {
  terraform_in "$1" state list 2>/dev/null | grep -qx "$2"
}

# A data volume that exists but is not in Terraform's state was made before Terraform managed
# it, or its state file was lost. Importing records it as it is, data included.
import_existing_volume() {
  docker volume inspect "${DATA_VOLUME}" >/dev/null 2>&1 || return 0
  in_terraform_state "${STORAGE_TERRAFORM_DIR}" "${VOLUME_RESOURCE}" && return 0
  terraform_in "${STORAGE_TERRAFORM_DIR}" init -input=false >/dev/null
  terraform_in "${STORAGE_TERRAFORM_DIR}" import -input=false "${VOLUME_RESOURCE}" "${DATA_VOLUME}"
}

terraform_apply() {
  # init prints a page of text on every run; its errors still reach the terminal.
  terraform_in "$1" init -input=false >/dev/null
  terraform_in "$1" apply -input=false -auto-approve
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
    in_terraform_state "${CLUSTER_TERRAFORM_DIR}" "${CLUSTER_RESOURCE}" ||
      die "cluster '${CLUSTER_NAME}' exists but is not in Terraform's state. Delete it with:" \
        "scripts/cluster.sh delete (the data volume is kept), then create it again"
    [[ -n "$(node_containers)" ]] ||
      die "cluster '${CLUSTER_NAME}' is stopped. Start it with: scripts/cluster.sh start"
  fi
  pass_kubeconfig_to_terraform
  import_existing_volume
  terraform_apply "${STORAGE_TERRAFORM_DIR}"
  terraform_apply "${CLUSTER_TERRAFORM_DIR}"
  wait_until_ready
  terraform_apply "${BOOTSTRAP_TERRAFORM_DIR}"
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
  # The storage class and Argo CD are deleted with the cluster, so Terraform is only told to
  # forget them. Uninstalling them first would need a running cluster and takes minutes.
  local -a in_cluster
  read_lines in_cluster < <(terraform_in "${BOOTSTRAP_TERRAFORM_DIR}" state list 2>/dev/null)
  if [[ ${#in_cluster[@]} -gt 0 ]]; then
    terraform_in "${BOOTSTRAP_TERRAFORM_DIR}" state rm "${in_cluster[@]}"
  fi
  if in_terraform_state "${CLUSTER_TERRAFORM_DIR}" "${CLUSTER_RESOURCE}"; then
    # destroy needs the provider, which is missing if .terraform was cleaned since create.
    terraform_in "${CLUSTER_TERRAFORM_DIR}" init -input=false >/dev/null
    terraform_in "${CLUSTER_TERRAFORM_DIR}" destroy -input=false -auto-approve
  else
    # A cluster Terraform does not know: made by an older version of this script, or its
    # state file was lost. Removing the node containers is what kind's own delete does.
    local -a nodes
    read_lines nodes < <(node_containers --all)
    docker rm --force --volumes "${nodes[@]}"
    # Terraform removes the cluster's kubeconfig entry on destroy; here nothing else does.
    kubectl config delete-context "${KUBE_CONTEXT}" >/dev/null 2>&1 || true
    kubectl config delete-cluster "${KUBE_CONTEXT}" >/dev/null 2>&1 || true
    kubectl config delete-user "${KUBE_CONTEXT}" >/dev/null 2>&1 || true
  fi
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
  echo "== Argo CD applications =="
  # Fails while Argo CD is not installed, which is the case between the two Terraform applies.
  kubectl --context "${KUBE_CONTEXT}" get applications.argoproj.io -n argocd 2>/dev/null ||
    echo "Argo CD is not installed yet."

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
