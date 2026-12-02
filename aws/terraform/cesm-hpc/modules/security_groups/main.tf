# =============================================================================
# Security Groups Configuration
# =============================================================================
# Security groups for ParallelCluster:
#   - Head Node: SSH, DCV, and internal cluster communication
#   - Compute Nodes: EFA traffic and internal cluster communication
# =============================================================================

# -----------------------------------------------------------------------------
# Head Node Security Group
# -----------------------------------------------------------------------------

resource "aws_security_group" "head_node" {
  name        = "${var.project_name}-head-node-sg"
  description = "Security group for ParallelCluster head node"
  vpc_id      = var.vpc_id

  tags = merge(var.additional_tags, {
    Name = "${var.project_name}-head-node-sg"
  })

  lifecycle {
    create_before_destroy = true
  }
}

# NOTE: No SSH ingress rule — all access is via SSM (no inbound ports needed)

# NICE DCV access (HTTPS on 8443) - internal only, use SSH tunnel
resource "aws_security_group_rule" "head_node_dcv" {
  count = var.enable_dcv ? 1 : 0

  type              = "ingress"
  from_port         = 8443
  to_port           = 8443
  protocol          = "tcp"
  cidr_blocks       = [var.vpc_cidr]
  security_group_id = aws_security_group.head_node.id
  description       = "NICE DCV remote desktop (VPC internal, SSH tunnel required)"
}

# Allow all traffic from compute nodes
resource "aws_security_group_rule" "head_node_from_compute" {
  type                     = "ingress"
  from_port                = 0
  to_port                  = 0
  protocol                 = "-1"
  source_security_group_id = aws_security_group.compute_node.id
  security_group_id        = aws_security_group.head_node.id
  description              = "All traffic from compute nodes"
}

# Allow all outbound traffic
resource "aws_security_group_rule" "head_node_egress" {
  type              = "egress"
  from_port         = 0
  to_port           = 0
  protocol          = "-1"
  cidr_blocks       = ["0.0.0.0/0"]
  security_group_id = aws_security_group.head_node.id
  description       = "All outbound traffic"
}

# -----------------------------------------------------------------------------
# Compute Node Security Group
# -----------------------------------------------------------------------------

resource "aws_security_group" "compute_node" {
  name        = "${var.project_name}-compute-node-sg"
  description = "Security group for ParallelCluster compute nodes with EFA"
  vpc_id      = var.vpc_id

  tags = merge(var.additional_tags, {
    Name = "${var.project_name}-compute-node-sg"
  })

  lifecycle {
    create_before_destroy = true
  }
}

# Allow all inbound traffic within the security group (required for EFA)
# EFA requires all ports open between nodes in the same security group
resource "aws_security_group_rule" "compute_node_internal_ingress" {
  type              = "ingress"
  from_port         = 0
  to_port           = 65535
  protocol          = "-1"
  self              = true
  security_group_id = aws_security_group.compute_node.id
  description       = "All inbound traffic within compute security group (EFA)"
}

# Allow all outbound traffic within the security group (required for EFA)
resource "aws_security_group_rule" "compute_node_internal_egress" {
  type              = "egress"
  from_port         = 0
  to_port           = 65535
  protocol          = "-1"
  self              = true
  security_group_id = aws_security_group.compute_node.id
  description       = "All outbound traffic within compute security group (EFA)"
}

# Allow all traffic from head node
resource "aws_security_group_rule" "compute_node_from_head" {
  type                     = "ingress"
  from_port                = 0
  to_port                  = 0
  protocol                 = "-1"
  source_security_group_id = aws_security_group.head_node.id
  security_group_id        = aws_security_group.compute_node.id
  description              = "All traffic from head node"
}

# Allow all outbound traffic (required for NAT Gateway, S3, etc.)
resource "aws_security_group_rule" "compute_node_egress" {
  type              = "egress"
  from_port         = 0
  to_port           = 0
  protocol          = "-1"
  cidr_blocks       = ["0.0.0.0/0"]
  security_group_id = aws_security_group.compute_node.id
  description       = "All outbound traffic"
}

# -----------------------------------------------------------------------------
# FSx for Lustre Security Group
# -----------------------------------------------------------------------------

resource "aws_security_group" "fsx" {
  name        = "${var.project_name}-fsx-sg"
  description = "Security group for FSx for Lustre"
  vpc_id      = var.vpc_id

  tags = merge(var.additional_tags, {
    Name = "${var.project_name}-fsx-sg"
  })

  lifecycle {
    create_before_destroy = true
  }
}

# Lustre traffic from head node (ports 988, 1021-1023)
resource "aws_security_group_rule" "fsx_from_head_988" {
  type                     = "ingress"
  from_port                = 988
  to_port                  = 988
  protocol                 = "tcp"
  source_security_group_id = aws_security_group.head_node.id
  security_group_id        = aws_security_group.fsx.id
  description              = "Lustre port 988 from head node"
}

resource "aws_security_group_rule" "fsx_from_head_1021_1023" {
  type                     = "ingress"
  from_port                = 1021
  to_port                  = 1023
  protocol                 = "tcp"
  source_security_group_id = aws_security_group.head_node.id
  security_group_id        = aws_security_group.fsx.id
  description              = "Lustre ports 1021-1023 from head node"
}

# Lustre traffic from compute nodes
resource "aws_security_group_rule" "fsx_from_compute_988" {
  type                     = "ingress"
  from_port                = 988
  to_port                  = 988
  protocol                 = "tcp"
  source_security_group_id = aws_security_group.compute_node.id
  security_group_id        = aws_security_group.fsx.id
  description              = "Lustre port 988 from compute nodes"
}

resource "aws_security_group_rule" "fsx_from_compute_1021_1023" {
  type                     = "ingress"
  from_port                = 1021
  to_port                  = 1023
  protocol                 = "tcp"
  source_security_group_id = aws_security_group.compute_node.id
  security_group_id        = aws_security_group.fsx.id
  description              = "Lustre ports 1021-1023 from compute nodes"
}

# FSx internal traffic
resource "aws_security_group_rule" "fsx_internal" {
  type              = "ingress"
  from_port         = 0
  to_port           = 0
  protocol          = "-1"
  self              = true
  security_group_id = aws_security_group.fsx.id
  description       = "FSx internal traffic"
}

# FSx outbound (for S3 data repository association)
resource "aws_security_group_rule" "fsx_egress" {
  type              = "egress"
  from_port         = 0
  to_port           = 0
  protocol          = "-1"
  cidr_blocks       = ["0.0.0.0/0"]
  security_group_id = aws_security_group.fsx.id
  description       = "All outbound traffic"
}
