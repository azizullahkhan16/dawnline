# The data volume is created by infra/terraform/storage, which must be applied first.
data "terraform_remote_state" "storage" {
  backend = "local"

  config = {
    path = "${path.module}/../storage/terraform.tfstate"
  }
}

resource "kind_cluster" "this" {
  name = var.cluster_name
  # The default returns as soon as the node containers exist, before the API server answers.
  wait_for_ready = true
  # Named even though it is kubectl's default file: left out, the provider also writes a second
  # copy of the cluster's admin kubeconfig into this folder (v0.13.0, resource_cluster.go).
  kubeconfig_path = pathexpand(var.kubeconfig_path)

  kind_config {
    kind        = "Cluster"
    api_version = "kind.x-k8s.io/v1alpha4"

    node {
      role  = "control-plane"
      image = var.node_image
    }

    # Workers, so workloads stay off the control plane as they would in a real cluster.
    dynamic "node" {
      for_each = range(var.worker_count)

      content {
        role  = "worker"
        image = var.node_image

        # Volume claims are stored on the data volume, so they outlive the cluster; kind
        # deletes a node's own disk with it. Every worker mounts the same volume, so a claim
        # finds its data whichever worker its pod is placed on. kind cannot mount a volume by
        # name (kubernetes-sigs/kind#1966), so this is the volume's folder on the Docker host.
        # A Windows folder is not used: Docker Desktop fixes its permissions at 777, which
        # breaks database start-up (docker/for-win#4824).
        extra_mounts {
          host_path = data.terraform_remote_state.storage.outputs.volume_mountpoint
          # Where kind's built-in provisioner stores volume claims (kind v0.33.0,
          # const_storage.go).
          container_path = "/var/local-path-provisioner"
        }
      }
    }
  }
}
