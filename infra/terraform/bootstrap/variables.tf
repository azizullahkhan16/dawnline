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

variable "repo_revision" {
  description = "Branch, tag or commit of repo_url that Argo CD deploys. Set it to a feature branch to try a change before it is merged."
  type        = string
  default     = "master"
}

variable "repo_url" {
  description = "Git repository that Argo CD reads deploy/ from. It must be readable without credentials."
  type        = string
  default     = "https://github.com/azizullahkhan16/dawnline.git"
}
