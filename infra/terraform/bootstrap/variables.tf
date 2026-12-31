variable "kube_context" {
  description = "kubectl context to install into: the kube_context output of infra/terraform/cluster."
  type        = string
  default     = "kind-dawnline"
}

variable "kubeconfig_path" {
  description = "kubeconfig file that holds the context."
  type        = string
  default     = "~/.kube/config"
}
