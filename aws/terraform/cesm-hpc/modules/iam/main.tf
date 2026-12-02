# =============================================================================
# IAM Roles and Policies
# =============================================================================
# IAM resources for ParallelCluster:
#   - Head Node Instance Profile (S3 access, FSx management)
#   - Additional policies for CESM data management
# =============================================================================

# -----------------------------------------------------------------------------
# Data Sources
# -----------------------------------------------------------------------------

data "aws_iam_policy_document" "ec2_assume_role" {
  statement {
    actions = ["sts:AssumeRole"]
    effect  = "Allow"

    principals {
      type        = "Service"
      identifiers = ["ec2.amazonaws.com"]
    }
  }
}

# -----------------------------------------------------------------------------
# S3 Access Policy for CESM Data
# -----------------------------------------------------------------------------

resource "aws_iam_policy" "cesm_s3_access" {
  name        = "${var.project_name}-cesm-s3-access"
  description = "S3 access policy for CESM data bucket"

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = concat([
      {
        Sid    = "ListBucket"
        Effect = "Allow"
        Action = [
          "s3:ListBucket",
          "s3:GetBucketLocation"
        ]
        Resource = "arn:aws:s3:::${var.s3_data_bucket}"
      },
      {
        Sid    = "ReadWriteBucket"
        Effect = "Allow"
        Action = [
          "s3:GetObject",
          "s3:GetObjectVersion",
          "s3:PutObject",
          "s3:DeleteObject"
        ]
        Resource = "arn:aws:s3:::${var.s3_data_bucket}/*"
      }
      ],
      # Read-only access to a shared input-data bucket (e.g. the org input bucket)
      # for clusters whose own data bucket is separate (dev). sync-input reads
      # CESM input from here. Skipped when unset or same as the data bucket.
      var.s3_input_bucket != "" && var.s3_input_bucket != var.s3_data_bucket ? [
        {
          Sid    = "ListInputBucket"
          Effect = "Allow"
          Action = [
            "s3:ListBucket",
            "s3:GetBucketLocation"
          ]
          Resource = "arn:aws:s3:::${var.s3_input_bucket}"
        },
        {
          Sid    = "ReadInputBucket"
          Effect = "Allow"
          Action = [
            "s3:GetObject",
            "s3:GetObjectVersion"
          ]
          Resource = "arn:aws:s3:::${var.s3_input_bucket}/*"
        }
      ] : []
    )
  })

  tags = var.additional_tags
}

# -----------------------------------------------------------------------------
# FSx Management Policy
# -----------------------------------------------------------------------------

resource "aws_iam_policy" "fsx_management" {
  name        = "${var.project_name}-fsx-management"
  description = "FSx for Lustre management policy for data repository tasks"

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid    = "FSxDescribe"
        Effect = "Allow"
        Action = [
          "fsx:DescribeFileSystems",
          "fsx:DescribeDataRepositoryTasks",
          "fsx:DescribeDataRepositoryAssociations"
        ]
        Resource = "*"
      },
      {
        Sid    = "FSxDataRepository"
        Effect = "Allow"
        Action = [
          "fsx:CreateDataRepositoryTask"
        ]
        Resource = "*"
        Condition = {
          StringEquals = {
            "aws:ResourceTag/Project" = var.project_name
          }
        }
      }
    ]
  })

  tags = var.additional_tags
}

# -----------------------------------------------------------------------------
# Head Node Additional Policies
# -----------------------------------------------------------------------------

# This policy is attached to the head node instance profile
# ParallelCluster creates its own base policies; this adds CESM-specific access
resource "aws_iam_policy" "head_node_additional" {
  name        = "${var.project_name}-head-node-additional"
  description = "Additional policies for ParallelCluster head node"

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid    = "CloudWatchLogs"
        Effect = "Allow"
        Action = [
          "logs:CreateLogGroup",
          "logs:CreateLogStream",
          "logs:PutLogEvents",
          "logs:DescribeLogStreams"
        ]
        Resource = "arn:aws:logs:${var.aws_region}:${var.account_id}:log-group:/aws/parallelcluster/*"
      },
      {
        Sid    = "EC2Describe"
        Effect = "Allow"
        Action = [
          "ec2:DescribeInstances",
          "ec2:DescribeInstanceStatus",
          "ec2:DescribeVolumes"
        ]
        Resource = "*"
      },
      {
        Sid    = "SSMParameters"
        Effect = "Allow"
        Action = [
          "ssm:GetParameter",
          "ssm:GetParameters"
        ]
        Resource = "arn:aws:ssm:${var.aws_region}:${var.account_id}:parameter/${var.ssm_parameter_prefix}/*"
      },
      {
        Sid    = "SecretsManagerCESM"
        Effect = "Allow"
        Action = [
          "secretsmanager:GetSecretValue"
        ]
        Resource = [
          for name in var.secret_names :
          "arn:aws:secretsmanager:${var.aws_region}:${var.account_id}:secret:${name}*"
        ]
      },
      {
        Sid    = "SSMSessionEncryption"
        Effect = "Allow"
        Action = [
          "kms:Decrypt",
          "kms:DescribeKey"
        ]
        Resource = concat([var.ssm_kms_key_arn], var.additional_ssm_kms_key_arns)
      },
      {
        Sid    = "SSMSessionLogsDescribe"
        Effect = "Allow"
        Action = [
          "logs:DescribeLogGroups"
        ]
        Resource = "*"
      },
      {
        Sid    = "SSMSessionLogsWrite"
        Effect = "Allow"
        Action = [
          "logs:CreateLogStream",
          "logs:PutLogEvents",
          "logs:DescribeLogStreams"
        ]
        Resource = concat(
          [var.ssm_log_group_arn, "${var.ssm_log_group_arn}:*"],
          flatten([for arn in var.additional_ssm_log_group_arns : [arn, "${arn}:*"]])
        )
      }
    ]
  })

  tags = var.additional_tags
}

# -----------------------------------------------------------------------------
# Analysis Workstation IAM Role and Instance Profile
# -----------------------------------------------------------------------------
# This instance profile is used by analysis workstations launched via
# `climorc aws ws launch`. It provides S3 access for mounting the CESM output bucket.

resource "aws_iam_role" "analysis_workstation" {
  name               = var.analysis_workstation_role_name
  description        = "IAM role for CESM analysis workstations with S3 access"
  assume_role_policy = data.aws_iam_policy_document.ec2_assume_role.json

  tags = merge(var.additional_tags, {
    Name = var.analysis_workstation_role_name
  })
}

resource "aws_iam_role_policy_attachment" "analysis_workstation_s3" {
  role       = aws_iam_role.analysis_workstation.name
  policy_arn = aws_iam_policy.cesm_s3_access.arn
}

# SSM access for keyless SSH via Session Manager
resource "aws_iam_role_policy_attachment" "analysis_workstation_ssm" {
  role       = aws_iam_role.analysis_workstation.name
  policy_arn = "arn:aws:iam::aws:policy/AmazonSSMManagedInstanceCore"
}

# KMS + CloudWatch permissions required by SSM Session Manager encryption
resource "aws_iam_role_policy" "analysis_workstation_ssm_session" {
  name = "SSMSessionEncryptionAndLogs"
  role = aws_iam_role.analysis_workstation.name

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid    = "SSMSessionEncryption"
        Effect = "Allow"
        Action = [
          "kms:Decrypt",
          "kms:GenerateDataKey",
          "kms:DescribeKey"
        ]
        Resource = concat([var.ssm_kms_key_arn], var.additional_ssm_kms_key_arns)
      },
      {
        Sid    = "SSMSessionLogsDescribe"
        Effect = "Allow"
        Action = [
          "logs:DescribeLogGroups"
        ]
        Resource = "*"
      },
      {
        Sid    = "SSMSessionLogsWrite"
        Effect = "Allow"
        Action = [
          "logs:CreateLogStream",
          "logs:PutLogEvents",
          "logs:DescribeLogStreams"
        ]
        Resource = concat(
          [var.ssm_log_group_arn, "${var.ssm_log_group_arn}:*"],
          flatten([for arn in var.additional_ssm_log_group_arns : [arn, "${arn}:*"]])
        )
      }
    ]
  })
}

# Caller-side permissions for climorc running ON the workstation to drive the
# cluster head node: resolve it by EC2 tags and open an SSM session for keyless
# SSH (job submission / monitoring / sync). This is what lets the workstation
# reach the cluster using its own instance role, with no copied credentials.
resource "aws_iam_role_policy" "analysis_workstation_cluster_access" {
  name = "ClusterSSMAccess"
  role = aws_iam_role.analysis_workstation.name

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid    = "DescribeInstances"
        Effect = "Allow"
        Action = [
          "ec2:DescribeInstances",
          "ec2:DescribeInstanceStatus"
        ]
        Resource = "*"
      },
      {
        Sid    = "StartSSMSession"
        Effect = "Allow"
        Action = ["ssm:StartSession"]
        Resource = [
          "arn:aws:ec2:${var.aws_region}:${var.account_id}:instance/*",
          # AWS-StartSSHSession is an AWS-MANAGED document: its ARN is account-less
          # (arn:aws:ssm:<region>::document/...). Scoping it with the account id
          # never matches, so ssm:StartSession is denied and SSH-over-SSM fails.
          "arn:aws:ssm:${var.aws_region}::document/AWS-StartSSHSession",
          "arn:aws:ssm:${var.aws_region}::document/SSM-SessionManagerRunShell"
        ]
      },
      {
        Sid    = "ManageOwnSSMSession"
        Effect = "Allow"
        Action = [
          "ssm:TerminateSession",
          "ssm:ResumeSession"
        ]
        Resource = "arn:aws:ssm:${var.aws_region}:${var.account_id}:session/*"
      }
    ]
  })
}

resource "aws_iam_instance_profile" "analysis_workstation" {
  name = var.analysis_workstation_role_name
  role = aws_iam_role.analysis_workstation.name

  tags = merge(var.additional_tags, {
    Name = var.analysis_workstation_role_name
  })
}
