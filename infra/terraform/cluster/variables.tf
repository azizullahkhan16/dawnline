variable "cluster_name" {
  description = "Name of the kind cluster. The kubectl context is kind-<name>."
  type        = string
  default     = "dawnline"
}

variable "kubeconfig_path" {
  description = "kubeconfig file that the cluster's entry is merged into."
  type        = string
  default     = "~/.kube/config"
}

variable "node_image" {
  description = "Image for every node, pinned by digest."
  type        = string
  # 1.36.4, not kind's default 1.37.0: Kubeflow Pipelines 2.18.3 is tested on 1.33, 1.34 and
  # 1.36, and KServe 0.21.0 needs 1.32 or newer. The digest is the one the kind v0.33.0
  # release notes list for this image.
  default = "kindest/node:v1.36.4@sha256:099e049362a1526b2db71494e1947aae99bd16290d7c895f2b7ea312e3cbfaed"
}

variable "worker_count" {
  description = "Number of worker nodes. Changing it replaces the cluster: kind cannot add a node to a running one."
  type        = number
  # Two, so that draining a node and spreading replicas over nodes can be tried. Both are
  # containers on one machine, so this does not protect against that machine failing.
  default = 2
}
