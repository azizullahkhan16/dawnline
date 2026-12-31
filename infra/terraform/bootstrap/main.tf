# What the cluster needs before Argo CD can manage the rest: storage that survives a rebuild,
# and Argo CD itself.

# Claims opt in with storageClassName: retained; everything else keeps kind's default class.
# Here and not under deploy/, because it only works together with the mount that
# infra/terraform/cluster gives every worker.
resource "kubernetes_storage_class_v1" "retained" {
  metadata {
    name = "retained"
  }

  # kind's built-in provisioner (local-path-provisioner v0.0.34 in kind v0.33.0).
  storage_provisioner = "rancher.io/local-path"

  parameters = {
    # One fixed folder per claim, so a rebuilt cluster finds the old data. The default folder
    # name includes the volume's random ID. The provisioner rejects any pattern that does not
    # start with exactly this, trailing slash included.
    pathPattern = "{{ .PVC.Namespace }}/{{ .PVC.Name }}/"
  }

  # Deleting a claim keeps its folder; with Delete the provisioner removes it.
  reclaim_policy = "Retain"
  # The folder is made on the node the pod is placed on. Workers mount the data volume; the
  # control plane does not.
  volume_binding_mode = "WaitForFirstConsumer"
}

resource "helm_release" "argocd" {
  name = "argocd"
  # The chart's OCI registry, not its https repository: for an https repository Helm also
  # reads the machine's own list of Helm repositories, and stops when a repository in that
  # list has lost its cached index.
  repository = "oci://ghcr.io/argoproj/argo-helm"
  chart      = "argo-cd"
  # Chart 10.21.2 installs Argo CD v3.6.7, which is tested on Kubernetes 1.34 to 1.37.
  version = "10.21.2"

  # Argo CD's own install files and its permissions assume this namespace name.
  namespace        = "argocd"
  create_namespace = true

  # The default is 5 minutes, too short for a first install that has to download every image.
  timeout = 900

  values = [yamlencode({
    # Single sign-on through Dex; the laptop has one user, who logs in as admin.
    dex = { enabled = false }
    # Sends messages to chat or email; nothing is set up to receive them.
    notifications = { enabled = false }
  })]
}
