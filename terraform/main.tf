// =========================================================================
// Terraform — Infrastructure as Code for the SRE project.
//
// This config uses the "docker" provider so it works on any machine that has
// Docker installed; no AWS/GCP account is required for the demo. It creates
// the network and persistent volume the rest of the system needs.
//
// To use a real cloud, swap this provider for "aws" / "google" / "azurerm".
// =========================================================================

terraform {
  required_version = ">= 1.3"
  required_providers {
    docker = {
      source  = "kreuzwerker/docker"
      version = "~> 3.0"
    }
  }
}

provider "docker" {}

# -----------------------------------------------------------------------------
# Variables
# -----------------------------------------------------------------------------
variable "network_name" {
  description = "Docker network used by every service."
  type        = string
  default     = "sre-net"
}

variable "postgres_volume" {
  description = "Named volume that persists Postgres data."
  type        = string
  default     = "sre-pgdata"
}

# -----------------------------------------------------------------------------
# Resources
# -----------------------------------------------------------------------------
resource "docker_network" "sre" {
  name   = var.network_name
  driver = "bridge"
}

resource "docker_volume" "pgdata" {
  name = var.postgres_volume
}

# -----------------------------------------------------------------------------
# Outputs
# -----------------------------------------------------------------------------
output "network_id" {
  value       = docker_network.sre.id
  description = "ID of the provisioned Docker network."
}

output "volume_name" {
  value       = docker_volume.pgdata.name
  description = "Name of the persistent Postgres volume."
}
