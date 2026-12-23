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

# Two grants AWS's own policies lack, each limited to climorc's clusters (all named
# cesm-*, as are climorc's IAM policies):
#  - AWS's IAM admin policy attaches only `parallelcluster*` policies to the roles it
#    creates; climorc's own (S3, FSx, head node, observability) go on them too, through
#    AdditionalIamPolicies.
#  - ParallelCluster copies the cluster's tags onto its CloudWatch alarms, and
#    CloudFormation now refuses that without cloudwatch:TagResource, which AWS's
#    policies do not grant: every new cluster rolled back on HeadNodeAlarm.
data "aws_caller_identity" "current" {}

data "aws_lambda_function" "api" {
  function_name = aws_cloudformation_stack.pcluster_api.outputs["ParallelClusterLambdaArn"]
}

locals {
  account     = data.aws_caller_identity.current.account_id
  lambda_role = element(split("/", data.aws_lambda_function.api.role), length(split("/", data.aws_lambda_function.api.role)) - 1)
  attach_statement = {
    Sid      = "AttachClimorcPoliciesToClusterRoles"
    Effect   = "Allow"
    Action   = ["iam:AttachRolePolicy", "iam:DetachRolePolicy"]
    Resource = "arn:aws:iam::${local.account}:role/parallelcluster/*"
    Condition = {
      ArnLike = { "iam:PolicyARN" = "arn:aws:iam::${local.account}:policy/cesm-*" }
    }
  }
  tag_alarms_statement = {
    Sid      = "TagClusterAlarms"
    Effect   = "Allow"
    Action   = ["cloudwatch:TagResource", "cloudwatch:UntagResource", "cloudwatch:ListTagsForResource"]
    Resource = "arn:aws:cloudwatch:${var.aws_region}:${local.account}:alarm:cesm-*"
  }
}

resource "aws_iam_role_policy" "climorc_cluster_grants" {
  name = "climorc-cluster-grants"
  role = local.lambda_role

  policy = jsonencode({
    Version   = "2012-10-17"
    Statement = concat([local.tag_alarms_statement], var.enable_iam_admin_access ? [local.attach_statement] : [])
  })
}
