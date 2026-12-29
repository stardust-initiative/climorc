# =============================================================================
# GuardDuty + Slack Alerts Pipeline
# =============================================================================

locals {
  enable_guardduty_alerts = var.slack_workspace_id != "" && var.slack_channel_id != ""
}

# -----------------------------------------------------------------------------
# GuardDuty Detector
# -----------------------------------------------------------------------------

resource "aws_guardduty_detector" "main" {
  count = var.enable_guardduty ? 1 : 0

  enable = true

  datasources {
    s3_logs {
      enable = true
    }
    malware_protection {
      scan_ec2_instance_with_findings {
        ebs_volumes {
          enable = true
        }
      }
    }
  }

  tags = merge(var.additional_tags, {
    Component = "security"
    Name      = "${var.project_name}-guardduty"
  })
}

# -----------------------------------------------------------------------------
# SNS Topic for GuardDuty Alerts
# -----------------------------------------------------------------------------

resource "aws_sns_topic" "guardduty_alerts" {
  count = local.enable_guardduty_alerts ? 1 : 0

  name = "${var.project_name}-guardduty-alerts"

  tags = merge(var.additional_tags, {
    Component = "security"
    Name      = "${var.project_name}-guardduty-alerts"
  })
}

resource "aws_sns_topic_policy" "guardduty_alerts" {
  count = local.enable_guardduty_alerts ? 1 : 0

  arn = aws_sns_topic.guardduty_alerts[0].arn

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid    = "AllowEventBridgePublish"
        Effect = "Allow"
        Principal = {
          Service = "events.amazonaws.com"
        }
        Action   = "sns:Publish"
        Resource = aws_sns_topic.guardduty_alerts[0].arn
      }
    ]
  })
}

# -----------------------------------------------------------------------------
# EventBridge Rule — Medium+ GuardDuty Findings
# -----------------------------------------------------------------------------

resource "aws_cloudwatch_event_rule" "guardduty_findings" {
  count = local.enable_guardduty_alerts ? 1 : 0

  name        = "${var.project_name}-guardduty-findings"
  description = "Capture GuardDuty findings with severity >= 4.0 (Medium+)"

  event_pattern = jsonencode({
    source      = ["aws.guardduty"]
    detail-type = ["GuardDuty Finding"]
    detail = {
      severity = [{ numeric = [">=", 4] }]
    }
  })

  tags = merge(var.additional_tags, {
    Component = "security"
    Name      = "${var.project_name}-guardduty-findings"
  })
}

resource "aws_cloudwatch_event_target" "guardduty_to_sns" {
  count = local.enable_guardduty_alerts ? 1 : 0

  rule      = aws_cloudwatch_event_rule.guardduty_findings[0].name
  target_id = "guardduty-to-sns"
  arn       = aws_sns_topic.guardduty_alerts[0].arn
}

# -----------------------------------------------------------------------------
# AWS Chatbot IAM Role
# -----------------------------------------------------------------------------

data "aws_iam_policy_document" "chatbot_assume_role" {
  count = local.enable_guardduty_alerts ? 1 : 0

  statement {
    actions = ["sts:AssumeRole"]
    effect  = "Allow"

    principals {
      type        = "Service"
      identifiers = ["chatbot.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "chatbot_guardduty" {
  count = local.enable_guardduty_alerts ? 1 : 0

  name               = "${var.project_name}-chatbot-guardduty"
  assume_role_policy = data.aws_iam_policy_document.chatbot_assume_role[0].json

  tags = merge(var.additional_tags, {
    Component = "security"
    Name      = "${var.project_name}-chatbot-guardduty"
  })
}

resource "aws_iam_role_policy" "chatbot_guardduty" {
  count = local.enable_guardduty_alerts ? 1 : 0

  name = "ChatbotGuardDutyReadOnly"
  role = aws_iam_role.chatbot_guardduty[0].name

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid    = "GuardDutyReadOnly"
        Effect = "Allow"
        Action = [
          "guardduty:GetFindings",
          "guardduty:ListFindings",
          "guardduty:GetDetector",
          "guardduty:ListDetectors"
        ]
        Resource = "*"
      },
      {
        Sid    = "CloudWatchReadOnly"
        Effect = "Allow"
        Action = [
          "cloudwatch:DescribeAlarms",
          "cloudwatch:GetMetricData"
        ]
        Resource = "*"
      }
    ]
  })
}

# -----------------------------------------------------------------------------
# AWS Chatbot Slack Channel Configuration
# -----------------------------------------------------------------------------

resource "aws_chatbot_slack_channel_configuration" "guardduty" {
  count = local.enable_guardduty_alerts ? 1 : 0

  configuration_name = "${var.project_name}-${var.guardduty_slack_channel_name}"
  iam_role_arn       = aws_iam_role.chatbot_guardduty[0].arn
  slack_channel_id   = var.slack_channel_id
  slack_team_id      = var.slack_workspace_id

  sns_topic_arns = [aws_sns_topic.guardduty_alerts[0].arn]

  logging_level = "ERROR"

  tags = merge(var.additional_tags, {
    Component = "security"
    Name      = "${var.project_name}-guardduty-alerts"
  })
}
