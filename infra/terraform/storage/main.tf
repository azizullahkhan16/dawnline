# In a folder and state of its own, apart from the cluster: destroying the cluster must not
# touch the data. A cloud setup keeps buckets and disks apart from the cluster the same way.
resource "docker_volume" "data" {
  name = var.volume_name

  lifecycle {
    # A destroy, or a change that would replace the volume, stops with an error instead of
    # deleting every tool's data. To erase the data on purpose: docker volume rm.
    prevent_destroy = true
  }
}
