# Terraform — Infrastructure Provisioning

This Terraform module provisions the infrastructure for the SRE microservices project.

For the demo we use the **`kreuzwerker/docker`** provider so it runs anywhere
Docker is installed — no cloud account required.

## Usage

```bash
cd terraform
terraform init
terraform plan
terraform apply -auto-approve
```

After applying:
- A Docker network `sre-net` is created.
- A named volume `sre-pgdata` is created for Postgres persistence.

These are the same network/volume names used by `docker-compose.yml`, so the
stack can be brought up immediately with:

```bash
cd ..
docker compose up -d
```

## Moving to real cloud

To swap the local provider for a real cloud, replace `main.tf` with the
appropriate provider block. Example for AWS EC2 (sketch):

```hcl
provider "aws" { region = "us-east-1" }

resource "aws_instance" "sre_node" {
  count         = 3
  ami           = "ami-xxxxxxxx"
  instance_type = "t3.medium"
  tags          = { Name = "sre-node-${count.index}" }
}
```

The rest of the project (Ansible playbooks, Docker images, k8s manifests)
works the same regardless of where the VMs come from.

## Destroy

```bash
terraform destroy -auto-approve
```
