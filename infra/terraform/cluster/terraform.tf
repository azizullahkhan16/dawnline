terraform {
  # 1.14.4 is the oldest release this was run with.
  required_version = ">= 1.14.0"

  required_providers {
    kind = {
      source = "tehcyx/kind"
      # Has kind v0.33.0 built in, the kind release whose notes list the node image digest in
      # variables.tf. A newer provider can bring a newer kind, with a different node image.
      version = "0.13.0"
    }
  }
}
