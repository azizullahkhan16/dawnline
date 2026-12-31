output "kube_context" {
  description = "kubectl context of the cluster; infra/terraform/bootstrap takes it as kube_context."
  value       = kind_cluster.this.context_name
}
