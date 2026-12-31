output "volume_mountpoint" {
  description = "Folder of the volume on the Docker host; infra/terraform/cluster mounts it into every worker."
  value       = docker_volume.data.mountpoint
}

output "volume_name" {
  description = "Name of the Docker volume."
  value       = docker_volume.data.name
}
