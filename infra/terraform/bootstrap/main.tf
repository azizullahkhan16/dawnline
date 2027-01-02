# What the cluster needs before Argo CD can manage the rest: storage that survives a rebuild,
# and Argo CD itself.

locals {
  # The Helm chart repositories that applications in deploy/apps install from. The project
  # below refuses a chart from anywhere else, so a new chart's repository is added here.
  chart_repositories = [
    "https://charts.external-secrets.io",
    "https://seaweedfs.github.io/seaweedfs/helm",
    # A chart kept in a container registry is named without a scheme (Argo CD's Helm guide).
    "ghcr.io/mlflow/charts",
  ]
}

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
    configs = {
      params = {
        # Argo CD serves plain HTTP. Its screen is opened through the shared gateway
        # (deploy/platform/argocd/route.yaml), and the default, HTTPS with a certificate
        # Argo CD signs itself, would have the gateway refuse the connection. Argo CD's
        # guide to the Gateway API gives this setting for a gateway that ends TLS itself.
        "server.insecure" = true
      }
      cm = {
        # Argo CD stopped judging the health of an Application in 1.8, so the root application
        # treats a child as ready the moment it exists. With this check, copied from Argo CD's
        # health documentation, a child is ready when what it installs is ready, and the
        # sync-wave order in deploy/apps can hold a tool back until the tools it needs are ready.
        "resource.customizations.health.argoproj.io_Application" = <<-EOT
          hs = {}
          hs.status = "Progressing"
          hs.message = ""
          if obj.status ~= nil then
            if obj.status.health ~= nil then
              hs.status = obj.status.health.status
              if obj.status.health.message ~= nil then
                hs.message = obj.status.health.message
              end
            end
          end
          return hs
        EOT
      }
    }
  })]
}

# The one Argo CD application that Terraform creates, and the project it belongs to. The
# application reads deploy/apps, where every other application is a file, so from here on a
# tool is added, changed or removed with a Git commit.
resource "helm_release" "root_application" {
  name       = "root-application"
  repository = "oci://ghcr.io/argoproj/argo-helm"
  # A chart of its own, not the extraObjects value of the chart above: Helm checks every object
  # against the cluster before it installs anything, and the Application type does not exist
  # until Argo CD is installed.
  chart   = "argocd-apps"
  version = "2.0.10"

  namespace = helm_release.argocd.namespace

  values = [yamlencode({
    # Argo CD's built-in project, default, allows any repository and any cluster, and its
    # docs recommend a dedicated project with explicit permissions.
    projects = {
      platform = {
        namespace   = helm_release.argocd.namespace
        description = "Tools the platform is made of, installed into this cluster."
        sourceRepos = concat([var.repo_url], local.chart_repositories)
        # Any namespace: each tool is installed into its own.
        destinations = [{ server = "https://kubernetes.default.svc", namespace = "*" }]
        # A project allows no cluster-wide objects unless they are listed. The tools bring
        # namespaces, CRDs, cluster roles and webhooks, so every kind is allowed.
        clusterResourceWhitelist = [{ group = "*", kind = "*" }]
      }
    }

    applications = {
      root = {
        namespace = helm_release.argocd.namespace
        # Deleting this application also deletes the applications it created; without the
        # finalizer they are left behind with nothing managing them (Argo CD, app deletion).
        finalizers = ["resources-finalizer.argocd.argoproj.io"]
        project    = "platform"

        source = {
          repoURL        = var.repo_url
          targetRevision = var.repo_revision
          path           = "deploy/apps"

          kustomize = {
            # Every application file in deploy/apps names this repository and a revision of
            # it. They are overwritten here, so that both are set in one place and a feature
            # branch or a fork is deployed as a whole, not mixed with master.
            # An application that installs a Helm chart says with the label
            # this-repo-source where this repository appears in it: "none", or
            # "first-of-several" when the chart's values or extra files come from here.
            patches = [
              {
                target = {
                  group         = "argoproj.io"
                  kind          = "Application"
                  labelSelector = "this-repo-source notin (none,first-of-several)"
                }
                patch = yamlencode([
                  { op = "replace", path = "/spec/source/repoURL", value = var.repo_url },
                  { op = "replace", path = "/spec/source/targetRevision", value = var.repo_revision },
                ])
              },
              {
                target = {
                  group         = "argoproj.io"
                  kind          = "Application"
                  labelSelector = "this-repo-source=first-of-several"
                }
                patch = yamlencode([
                  { op = "replace", path = "/spec/sources/0/repoURL", value = var.repo_url },
                  { op = "replace", path = "/spec/sources/0/targetRevision", value = var.repo_revision },
                ])
              },
            ]
          }
        }

        destination = {
          # The cluster Argo CD itself runs in.
          server    = "https://kubernetes.default.svc"
          namespace = helm_release.argocd.namespace
        }

        syncPolicy = {
          # The default is to only report a difference and wait for a manual sync.
          automated = {
            # Removing an application's file from deploy/apps removes the application.
            prune = true
            # A change made by hand in the cluster is undone.
            selfHeal = true
          }
        }
      }
    }
  })]
}
