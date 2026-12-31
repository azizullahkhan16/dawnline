variable "volume_name" {
  description = "Name of the Docker volume that holds every volume claim of the retained storage class."
  type        = string
  default     = "dawnline-data"
}
