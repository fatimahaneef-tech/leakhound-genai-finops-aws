data "aws_iam_policy_document" "lambda_trust" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["lambda.amazonaws.com"]
    }
  }
}

# ── Scanner: read-only on resources, write only to its own storage ───────────
resource "aws_iam_role" "scanner" {
  name               = "${var.name}-scanner"
  assume_role_policy = data.aws_iam_policy_document.lambda_trust.json
}

data "aws_iam_policy_document" "scanner" {
  statement {
    sid = "ReadOnlyDiscovery"
    actions = [
      "ec2:DescribeVolumes", "ec2:DescribeAddresses", "ec2:DescribeSnapshots", "ec2:DescribeImages",
      "ec2:DescribeInstances", "ec2:DescribeNatGateways", "ec2:DescribeTags",
      "elasticloadbalancing:DescribeLoadBalancers", "elasticloadbalancing:DescribeTargetGroups",
      "elasticloadbalancing:DescribeTargetHealth", "elasticloadbalancing:DescribeTags",
      "cloudwatch:GetMetricStatistics", "ce:GetCostAndUsage", "sts:GetCallerIdentity",
    ]
    resources = ["*"] # Describe* actions do not support resource-level permissions
  }
  statement {
    sid       = "OwnStorage"
    actions   = ["dynamodb:BatchWriteItem", "dynamodb:PutItem"]
    resources = [aws_dynamodb_table.findings.arn]
  }
  statement {
    sid       = "Reports"
    actions   = ["s3:PutObject", "s3:GetObject"]
    resources = ["${aws_s3_bucket.reports.arn}/reports/*"]
  }
  statement {
    actions   = ["sns:Publish"]
    resources = [aws_sns_topic.alerts.arn]
  }
  statement {
    actions   = ["ssm:GetParameter"]
    resources = compact([aws_ssm_parameter.approval_secret.arn, var.slack_webhook_url == "" ? "" : aws_ssm_parameter.slack[0].arn])
  }
  dynamic "statement" {
    for_each = var.bedrock_model_id == "" ? [] : [1]
    content {
      sid       = "AiSummary"
      actions   = ["bedrock:InvokeModel", "bedrock:Converse"]
      resources = ["*"] # inference profiles route across regions; narrow to your model ARN if you prefer
    }
  }
}

resource "aws_iam_role_policy" "scanner" {
  role   = aws_iam_role.scanner.id
  policy = data.aws_iam_policy_document.scanner.json
}

resource "aws_iam_role_policy_attachment" "scanner_logs" {
  role       = aws_iam_role.scanner.name
  policy_arn = "arn:${data.aws_partition.current.partition}:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole"
}

resource "aws_iam_role_policy_attachment" "scanner_xray" {
  role       = aws_iam_role.scanner.name
  policy_arn = "arn:${data.aws_partition.current.partition}:iam::aws:policy/AWSXRayDaemonWriteAccess"
}

# ── Approver: only the four safe fixes, only on resources without the ignore tag
resource "aws_iam_role" "approver" {
  name               = "${var.name}-approver"
  assume_role_policy = data.aws_iam_policy_document.lambda_trust.json
}

data "aws_iam_policy_document" "approver" {
  statement {
    sid       = "Read"
    actions   = ["ec2:DescribeVolumes", "ec2:DescribeAddresses", "ec2:DescribeSnapshots", "ec2:DescribeTags"]
    resources = ["*"]
  }
  statement {
    sid       = "SafeFixes"
    actions   = ["ec2:CreateSnapshot", "ec2:DeleteVolume", "ec2:ModifyVolume", "ec2:DeleteSnapshot", "ec2:ReleaseAddress"]
    resources = ["*"]
    condition {
      test     = "StringNotEquals"
      variable = "aws:ResourceTag/leakhound:ignore"
      values   = ["true"]
    }
  }
  statement {
    sid       = "TagBackups"
    actions   = ["ec2:CreateTags"]
    resources = ["arn:${data.aws_partition.current.partition}:ec2:*::snapshot/*"]
    condition {
      test     = "StringEquals"
      variable = "ec2:CreateAction"
      values   = ["CreateSnapshot"]
    }
  }
  statement {
    actions   = ["dynamodb:GetItem", "dynamodb:UpdateItem"]
    resources = [aws_dynamodb_table.findings.arn]
  }
  statement {
    actions   = ["ssm:GetParameter"]
    resources = [aws_ssm_parameter.approval_secret.arn]
  }
}

resource "aws_iam_role_policy" "approver" {
  role   = aws_iam_role.approver.id
  policy = data.aws_iam_policy_document.approver.json
}

resource "aws_iam_role_policy_attachment" "approver_logs" {
  role       = aws_iam_role.approver.name
  policy_arn = "arn:${data.aws_partition.current.partition}:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole"
}

resource "aws_iam_role_policy_attachment" "approver_xray" {
  role       = aws_iam_role.approver.name
  policy_arn = "arn:${data.aws_partition.current.partition}:iam::aws:policy/AWSXRayDaemonWriteAccess"
}

# ── Scheduler may invoke only the scanner ────────────────────────────────────
resource "aws_iam_role" "scheduler" {
  name = "${var.name}-scheduler"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "scheduler.amazonaws.com" }
      Action    = "sts:AssumeRole"
      Condition = { StringEquals = { "aws:SourceAccount" = local.account_id } }
    }]
  })
}

resource "aws_iam_role_policy" "scheduler" {
  role = aws_iam_role.scheduler.id
  policy = jsonencode({
    Version   = "2012-10-17"
    Statement = [{ Effect = "Allow", Action = "lambda:InvokeFunction", Resource = aws_lambda_function.scanner.arn }]
  })
}
