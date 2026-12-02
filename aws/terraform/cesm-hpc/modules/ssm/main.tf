# =============================================================================
# SSM Session Manager Hardening
# =============================================================================
# Configures SSM Session Manager with:
#   - KMS encryption for session data in transit
#   - CloudWatch logging for session audit trail
#   - 30-minute idle timeout
#   - Shell profile that switches to ubuntu user
#
# Existing SSH key-based access is NOT affected by this configuration.
# =============================================================================

# -----------------------------------------------------------------------------
# KMS Key for SSM Session Encryption
# -----------------------------------------------------------------------------

resource "aws_kms_key" "ssm_session" {
  description             = "KMS key for SSM Session Manager encryption and log group"
  deletion_window_in_days = 14
  enable_key_rotation     = true

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid    = "EnableRootAccountAccess"
        Effect = "Allow"
        Principal = {
          AWS = "arn:aws:iam::${var.account_id}:root"
        }
        Action   = "kms:*"
        Resource = "*"
      },
      {
        Sid    = "AllowCloudWatchLogs"
        Effect = "Allow"
        Principal = {
          Service = "logs.${var.aws_region}.amazonaws.com"
        }
        Action = [
          "kms:Encrypt*",
          "kms:Decrypt*",
          "kms:ReEncrypt*",
          "kms:GenerateDataKey*",
          "kms:Describe*"
        ]
        Resource = "*"
        Condition = {
          ArnLike = {
            "kms:EncryptionContext:aws:logs:arn" = "arn:aws:logs:${var.aws_region}:${var.account_id}:log-group:/aws/ssm/${var.project_name}"
          }
        }
      }
    ]
  })

  tags = merge(var.additional_tags, {
    Name = "${var.project_name}-ssm-session-key"
  })
}

resource "aws_kms_alias" "ssm_session" {
  name          = "alias/${var.project_name}-ssm-session"
  target_key_id = aws_kms_key.ssm_session.key_id
}

# -----------------------------------------------------------------------------
# CloudWatch Log Group for SSM Session Logs
# -----------------------------------------------------------------------------

resource "aws_cloudwatch_log_group" "ssm_sessions" {
  name              = "/aws/ssm/${var.project_name}"
  retention_in_days = 14
  kms_key_id        = aws_kms_key.ssm_session.arn

  tags = merge(var.additional_tags, {
    Name = "${var.project_name}-ssm-sessions"
  })
}

# -----------------------------------------------------------------------------
# SSM Session Manager Preferences
# -----------------------------------------------------------------------------
# This document overrides the default SSM Session Manager settings for the
# account/region. It enforces encryption, logging, and idle timeout for all
# SSM sessions.

resource "aws_ssm_document" "session_manager_prefs" {
  count           = var.create_ssm_document ? 1 : 0
  name            = var.ssm_document_name
  document_type   = "Session"
  document_format = "JSON"

  content = jsonencode({
    schemaVersion = "1.0"
    description   = "SSM Session Manager preferences for ${var.project_name}"
    sessionType   = "Standard_Stream"
    inputs = {
      kmsKeyId                    = aws_kms_key.ssm_session.arn
      cloudWatchLogGroupName      = aws_cloudwatch_log_group.ssm_sessions.name
      cloudWatchEncryptionEnabled = true
      idleSessionTimeout          = "30"
      shellProfile = {
        linux = "exec sudo -u ${var.ssh_user} -i"
      }
    }
  })

  tags = merge(var.additional_tags, {
    Name = "${var.project_name}-ssm-session-prefs"
  })
}
