# The ParallelCluster API for one region (deploy once per region, before its first
# cluster).
#
# Every ParallelCluster in a region is created through this stack: an API Gateway, a
# Lambda and their IAM roles, from AWS's own template for the given version. It is
# not part of any cluster's state on purpose: destroying a cluster must not take the
# API away from the other clusters of its region. A cluster finds the stack by name
# and reads its ParallelClusterApiUserRole output (aws/terraform/cesm-hpc).
#
# A stack created by hand earlier can be adopted rather than recreated:
#   climorc tf init aws-pcluster-api-<region>
#   terraform -chdir=$(climorc tf render aws-pcluster-api-<region>) \
#     import aws_cloudformation_stack.pcluster_api ParallelClusterApi

resource "aws_cloudformation_stack" "pcluster_api" {
  name         = var.stack_name
  template_url = "https://${var.aws_region}-aws-parallelcluster.s3.${var.aws_region}.amazonaws.com/parallelcluster/${var.pcluster_version}/api/parallelcluster-api.yaml"
  capabilities = ["CAPABILITY_NAMED_IAM", "CAPABILITY_AUTO_EXPAND"]

  parameters = {
    EnableIamAdminAccess = var.enable_iam_admin_access ? "true" : "false"
  }

  timeouts {
    create = "30m"
    update = "30m"
    delete = "30m"
  }
}
