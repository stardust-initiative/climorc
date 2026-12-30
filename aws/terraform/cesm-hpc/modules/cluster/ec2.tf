# =============================================================================
# EC2 Resources
# =============================================================================
# EC2-related resources for ParallelCluster.
# =============================================================================

resource "aws_key_pair" "cesm" {
  count      = var.create_key_pair && var.key_name != "" ? 1 : 0
  key_name   = var.key_name
  public_key = file(pathexpand(var.public_key_path))

  tags = merge(var.additional_tags, {
    Name      = var.key_name
    Project   = var.project_name
    Component = "access"
  })
}
