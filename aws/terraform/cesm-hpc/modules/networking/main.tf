# =============================================================================
# VPC and Networking Configuration
# =============================================================================
# Creates a VPC with:
#   - Public subnets for Head Node (with Internet Gateway)
#   - Private subnets for Compute Nodes (with NAT Gateway)
#   - VPC Endpoints for S3 (cost optimization)
#
# When create_vpc = false, looks up an existing VPC by name tag and discovers
# its public/private subnets via the "Type" tag.
# =============================================================================

# -----------------------------------------------------------------------------
# Data sources for existing VPC (when create_vpc = false)
# -----------------------------------------------------------------------------

data "aws_vpc" "existing" {
  count = var.create_vpc ? 0 : 1

  filter {
    name   = "tag:Name"
    values = [var.existing_vpc_name]
  }
}

data "aws_subnets" "existing_public" {
  count = var.create_vpc ? 0 : 1

  filter {
    name   = "vpc-id"
    values = [data.aws_vpc.existing[0].id]
  }
  filter {
    name   = "tag:Type"
    values = ["public"]
  }
}

data "aws_subnets" "existing_private" {
  count = var.create_vpc ? 0 : 1

  filter {
    name   = "vpc-id"
    values = [data.aws_vpc.existing[0].id]
  }
  filter {
    name   = "tag:Type"
    values = ["private"]
  }
}

# -----------------------------------------------------------------------------
# Locals — abstract over created vs. existing resources
# -----------------------------------------------------------------------------

locals {
  vpc_id             = var.create_vpc ? aws_vpc.main[0].id : data.aws_vpc.existing[0].id
  public_subnet_ids  = var.create_vpc ? aws_subnet.public[*].id : data.aws_subnets.existing_public[0].ids
  private_subnet_ids = var.create_vpc ? aws_subnet.private[*].id : data.aws_subnets.existing_private[0].ids
  public_subnet_id   = local.public_subnet_ids[0]
  private_subnet_id  = local.private_subnet_ids[0]
  nat_gateway_ips    = var.create_vpc ? aws_eip.nat[*].public_ip : []
}

# -----------------------------------------------------------------------------
# VPC
# -----------------------------------------------------------------------------

resource "aws_vpc" "main" {
  count = var.create_vpc ? 1 : 0

  cidr_block           = var.vpc_cidr
  enable_dns_hostnames = true
  enable_dns_support   = true

  tags = merge(var.additional_tags, {
    Name = "${var.project_name}-vpc"
  })
}

# -----------------------------------------------------------------------------
# Internet Gateway
# -----------------------------------------------------------------------------

resource "aws_internet_gateway" "main" {
  count = var.create_vpc ? 1 : 0

  vpc_id = aws_vpc.main[0].id

  tags = merge(var.additional_tags, {
    Name = "${var.project_name}-igw"
  })
}

# -----------------------------------------------------------------------------
# Public Subnets (Head Node)
# -----------------------------------------------------------------------------

resource "aws_subnet" "public" {
  count = var.create_vpc ? length(var.public_subnet_cidrs) : 0

  vpc_id                  = aws_vpc.main[0].id
  cidr_block              = var.public_subnet_cidrs[count.index]
  availability_zone       = var.availability_zone_names[count.index]
  map_public_ip_on_launch = true

  tags = merge(var.additional_tags, {
    Name = "${var.project_name}-public-${count.index + 1}"
    Type = "public"
  })
}

# Public Route Table
resource "aws_route_table" "public" {
  count = var.create_vpc ? 1 : 0

  vpc_id = aws_vpc.main[0].id

  route {
    cidr_block = "0.0.0.0/0"
    gateway_id = aws_internet_gateway.main[0].id
  }

  tags = merge(var.additional_tags, {
    Name = "${var.project_name}-public-rt"
  })
}

# Associate public subnets with public route table
resource "aws_route_table_association" "public" {
  count = var.create_vpc ? length(var.public_subnet_cidrs) : 0

  subnet_id      = aws_subnet.public[count.index].id
  route_table_id = aws_route_table.public[0].id
}

# -----------------------------------------------------------------------------
# Private Subnets (Compute Nodes)
# -----------------------------------------------------------------------------

resource "aws_subnet" "private" {
  count = var.create_vpc ? length(var.private_subnet_cidrs) : 0

  vpc_id     = aws_vpc.main[0].id
  cidr_block = var.private_subnet_cidrs[count.index]
  # First private subnet uses compute_availability_zone for HPC instance support
  availability_zone       = count.index == 0 ? var.compute_availability_zone : var.availability_zone_names[count.index]
  map_public_ip_on_launch = false

  tags = merge(var.additional_tags, {
    Name = "${var.project_name}-private-${count.index + 1}"
    Type = "private"
  })
}

# -----------------------------------------------------------------------------
# NAT Gateway (for private subnet internet access)
# -----------------------------------------------------------------------------

# Elastic IP for NAT Gateway
resource "aws_eip" "nat" {
  count = var.create_vpc ? (var.enable_nat_gateway ? (var.single_nat_gateway ? 1 : length(var.public_subnet_cidrs)) : 0) : 0

  domain = "vpc"

  tags = merge(var.additional_tags, {
    Name = "${var.project_name}-nat-eip-${count.index + 1}"
  })

  depends_on = [aws_internet_gateway.main]
}

# NAT Gateway
resource "aws_nat_gateway" "main" {
  count = var.create_vpc ? (var.enable_nat_gateway ? (var.single_nat_gateway ? 1 : length(var.public_subnet_cidrs)) : 0) : 0

  allocation_id = aws_eip.nat[count.index].id
  subnet_id     = aws_subnet.public[count.index].id

  tags = merge(var.additional_tags, {
    Name = "${var.project_name}-nat-${count.index + 1}"
  })

  depends_on = [aws_internet_gateway.main]
}

# Private Route Tables
resource "aws_route_table" "private" {
  count = var.create_vpc ? length(var.private_subnet_cidrs) : 0

  vpc_id = aws_vpc.main[0].id

  tags = merge(var.additional_tags, {
    Name = "${var.project_name}-private-rt-${count.index + 1}"
  })
}

# Route to NAT Gateway for private subnets
resource "aws_route" "private_nat" {
  count = var.create_vpc ? (var.enable_nat_gateway ? length(var.private_subnet_cidrs) : 0) : 0

  route_table_id         = aws_route_table.private[count.index].id
  destination_cidr_block = "0.0.0.0/0"
  nat_gateway_id         = var.single_nat_gateway ? aws_nat_gateway.main[0].id : aws_nat_gateway.main[count.index].id
}

# Associate private subnets with private route tables
resource "aws_route_table_association" "private" {
  count = var.create_vpc ? length(var.private_subnet_cidrs) : 0

  subnet_id      = aws_subnet.private[count.index].id
  route_table_id = aws_route_table.private[count.index].id
}

# -----------------------------------------------------------------------------
# VPC Endpoints (Cost Optimization)
# -----------------------------------------------------------------------------

# S3 Gateway Endpoint (free, reduces NAT Gateway costs)
resource "aws_vpc_endpoint" "s3" {
  count = var.create_vpc ? 1 : 0

  vpc_id            = aws_vpc.main[0].id
  service_name      = "com.amazonaws.${var.aws_region}.s3"
  vpc_endpoint_type = "Gateway"

  route_table_ids = concat(
    [aws_route_table.public[0].id],
    aws_route_table.private[*].id
  )

  tags = merge(var.additional_tags, {
    Name = "${var.project_name}-s3-endpoint"
  })
}

# DynamoDB Gateway Endpoint (free, used by ParallelCluster)
resource "aws_vpc_endpoint" "dynamodb" {
  count = var.create_vpc ? 1 : 0

  vpc_id            = aws_vpc.main[0].id
  service_name      = "com.amazonaws.${var.aws_region}.dynamodb"
  vpc_endpoint_type = "Gateway"

  route_table_ids = concat(
    [aws_route_table.public[0].id],
    aws_route_table.private[*].id
  )

  tags = merge(var.additional_tags, {
    Name = "${var.project_name}-dynamodb-endpoint"
  })
}
