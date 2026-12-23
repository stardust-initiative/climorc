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

# AWS's IAM admin policy lets the API attach only `parallelcluster*` policies to the
# roles it creates. climorc's own policies (S3, FSx, head node, observability: all
# named cesm-*) go on those roles too, through AdditionalIamPolicies, so allow
# attaching exactly those, to exactly those roles.
data "aws_caller_identity" "current" {}

data "aws_lambda_function" "api" {
  count         = var.enable_iam_admin_access ? 1 : 0
  function_name = aws_cloudformation_stack.pcluster_api.outputs["ParallelClusterLambdaArn"]
}

resource "aws_iam_role_policy" "attach_climorc_policies" {
  count = var.enable_iam_admin_access ? 1 : 0
  name  = "climorc-attach-cluster-policies"
  role  = element(split("/", data.aws_lambda_function.api[0].role), length(split("/", data.aws_lambda_function.api[0].role)) - 1)

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Sid      = "AttachClimorcPoliciesToClusterRoles"
      Effect   = "Allow"
      Action   = ["iam:AttachRolePolicy", "iam:DetachRolePolicy"]
      Resource = "arn:aws:iam::${data.aws_caller_identity.current.account_id}:role/parallelcluster/*"
      Condition = {
        ArnLike = { "iam:PolicyARN" = "arn:aws:iam::${data.aws_caller_identity.current.account_id}:policy/cesm-*" }
      }
    }]
  })
}
