# One-time access setup for a new AWS account. Applied by hand, not by climorc:
# see docs/aws-account-bootstrap.md.

variable "aws_region" {
  description = "Region of the account's IAM Identity Center instance (Identity Center is regional; the IAM resources are global)."
  type        = string
}

provider "aws" {
  region = var.aws_region
}

variable "admin_email" {
  description = "Email for the IAM Identity Center admin user (personal/account-specific). Set at apply (e.g. -var admin_email=you@example.com); no default — an invite is sent here."
  type        = string
  default     = ""
}

variable "github_actions_sub" {
  description = "GitHub Actions OIDC subject the terraform-runner role trusts, e.g. \"repo:my-org/my-repo:environment:production\". See docs/aws-account-bootstrap.md."
  type        = string
  default     = ""
}

variable "admin_user_name" {
  description = "Display/login name for the IAM Identity Center admin user."
  type        = string
  default     = "AdminOps"
}

# --- 1. GITHUB ACTIONS OIDC (For the Robots) ---

resource "aws_iam_openid_connect_provider" "github" {
  url             = "https://token.actions.githubusercontent.com"
  client_id_list  = ["sts.amazonaws.com"]
  thumbprint_list = ["6938fd4d98bab03faadb97b34396831e3780aea1"]
}

resource "aws_iam_role" "terraform_runner" {
  name = "terraform-runner-role"

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Action = "sts:AssumeRoleWithWebIdentity"
        Effect = "Allow"
        Principal = {
          Federated = aws_iam_openid_connect_provider.github.arn
        }
        Condition = {
          StringLike = {
            "token.actions.githubusercontent.com:sub" = var.github_actions_sub
          }
          StringEquals = {
            "token.actions.githubusercontent.com:aud" = "sts.amazonaws.com"
          }
        }
      }
    ]
  })
}

resource "aws_iam_role_policy_attachment" "admin" {
  role       = aws_iam_role.terraform_runner.name
  policy_arn = "arn:aws:iam::aws:policy/AdministratorAccess"
}

# --- 2. IAM IDENTITY CENTER (For Humans) ---

# Get the existing SSO Instance (Created manually in Console)
data "aws_ssoadmin_instances" "this" {}

# Create a Permission Set (The "Role" you will assume)
resource "aws_ssoadmin_permission_set" "admin" {
  name         = "SuperAdmin"
  instance_arn = tolist(data.aws_ssoadmin_instances.this.arns)[0]
}

# Give it Administrator Access
resource "aws_ssoadmin_managed_policy_attachment" "admin" {
  instance_arn       = tolist(data.aws_ssoadmin_instances.this.arns)[0]
  permission_set_arn = aws_ssoadmin_permission_set.admin.arn
  managed_policy_arn = "arn:aws:iam::aws:policy/AdministratorAccess"
}

# Create a User in the Built-in Directory
resource "aws_identitystore_user" "me" {
  identity_store_id = tolist(data.aws_ssoadmin_instances.this.identity_store_ids)[0]

  display_name = var.admin_user_name
  user_name    = var.admin_user_name # This is your login username
  name {
    given_name  = "Admin"
    family_name = "User"
  }
  emails {
    value   = var.admin_email # invite is sent here; set -var admin_email=...
    primary = true
  }
}

# Assign the User to the Permission Set on your Account
resource "aws_ssoadmin_account_assignment" "me_to_account" {
  instance_arn       = tolist(data.aws_ssoadmin_instances.this.arns)[0]
  permission_set_arn = aws_ssoadmin_permission_set.admin.arn

  principal_id   = aws_identitystore_user.me.user_id
  principal_type = "USER"

  target_id   = data.aws_caller_identity.current.account_id
  target_type = "AWS_ACCOUNT"
}

data "aws_caller_identity" "current" {}
