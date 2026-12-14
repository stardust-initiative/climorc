# Slurm accounting database (external MySQL for slurmdbd).
#
# ParallelCluster Slurm accounting needs an external MySQL-compatible database. This
# module creates it (RDS MySQL) + a password secret + a security group, all NON-
# disruptively — it does not touch the running cluster. Wiring the cluster to it
# (Scheduling/SlurmSettings/Database in the cluster config) is gated separately
# (`enable_slurm_accounting`) because that update requires stopping the compute fleet.

terraform {
  required_providers {
    aws    = { source = "hashicorp/aws", version = ">= 5.0" }
    random = { source = "hashicorp/random", version = ">= 3.0" }
  }
}

resource "random_password" "db" {
  length  = 30
  special = false # slurmdbd/URI-safe
}

# ParallelCluster expects the secret to contain the password as a plain string.
resource "aws_secretsmanager_secret" "db" {
  name = "${var.name_prefix}-slurm-accounting-db"
  tags = var.tags
}

resource "aws_secretsmanager_secret_version" "db" {
  secret_id     = aws_secretsmanager_secret.db.id
  secret_string = random_password.db.result
}

# RDS subnet groups require ≥2 AZs. The cluster's private subnets are single-AZ (HPC
# placement), so add a small dedicated private DB subnet in a second AZ and pair it
# with an existing one. The second AZ is the region's first standard AZ that is not
# the private subnet's, unless `db_subnet_az` names one.
data "aws_subnet" "private" {
  id = var.private_subnet_ids[0]
}

data "aws_availability_zones" "standard" {
  state = "available"
  filter {
    name   = "opt-in-status"
    values = ["opt-in-not-required"]
  }
}

locals {
  db_subnet_az = var.db_subnet_az != "" ? var.db_subnet_az : [
    for az in sort(data.aws_availability_zones.standard.names) : az if az != data.aws_subnet.private.availability_zone
  ][0]
}

resource "aws_subnet" "db_second_az" {
  vpc_id            = var.vpc_id
  cidr_block        = var.db_subnet_cidr
  availability_zone = local.db_subnet_az
  tags              = merge(var.tags, { Name = "${var.name_prefix}-slurm-accounting-db" })
}

resource "aws_route_table_association" "db_second_az" {
  subnet_id      = aws_subnet.db_second_az.id
  route_table_id = var.private_route_table_id
}

resource "aws_db_subnet_group" "db" {
  name       = "${var.name_prefix}-slurm-accounting"
  subnet_ids = concat([var.private_subnet_ids[0]], [aws_subnet.db_second_az.id])
  tags       = var.tags
}

resource "aws_security_group" "db" {
  name        = "${var.name_prefix}-slurm-accounting-db"
  description = "MySQL access for slurmdbd from the cluster VPC"
  vpc_id      = var.vpc_id

  ingress {
    description = "MySQL from the cluster VPC (head node runs slurmdbd)"
    from_port   = 3306
    to_port     = 3306
    protocol    = "tcp"
    cidr_blocks = [var.allowed_cidr]
  }

  egress {
    from_port   = 0
    to_port     = 0
    protocol    = "-1"
    cidr_blocks = ["0.0.0.0/0"]
  }

  tags = var.tags
}

resource "aws_db_instance" "db" {
  identifier     = "${var.name_prefix}-slurm-accounting"
  engine         = "mysql"
  engine_version = "8.0"
  instance_class = var.instance_class

  allocated_storage     = 20
  max_allocated_storage = 100
  storage_type          = "gp3"
  storage_encrypted     = true

  username = var.db_username
  password = random_password.db.result

  db_subnet_group_name   = aws_db_subnet_group.db.name
  vpc_security_group_ids = [aws_security_group.db.id]
  publicly_accessible    = false
  multi_az               = false

  backup_retention_period = 7
  skip_final_snapshot     = true
  deletion_protection     = false
  apply_immediately       = true

  tags = var.tags
}
