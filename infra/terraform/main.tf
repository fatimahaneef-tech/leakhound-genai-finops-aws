locals {
  account_id = data.aws_caller_identity.current.account_id
  src_dir    = "${path.module}/../../src"
  common_env = {
    REGIONS               = join(",", var.scan_regions)
    FINDINGS_TABLE        = aws_dynamodb_table.findings.name
    REPORTS_BUCKET        = aws_s3_bucket.reports.bucket
    TOPIC_ARN             = aws_sns_topic.alerts.arn
    APPROVAL_SECRET_PARAM = aws_ssm_parameter.approval_secret.name
    API_URL               = aws_apigatewayv2_api.approvals.api_endpoint
    DRY_RUN               = tostring(var.dry_run)
    BEDROCK_MODEL_ID      = var.bedrock_model_id
    BEDROCK_REGION        = var.bedrock_region
    ENABLE_COST_EXPLORER  = tostring(var.enable_cost_explorer)
    SLACK_WEBHOOK_PARAM   = var.slack_webhook_url == "" ? "" : aws_ssm_parameter.slack[0].name
    MIN_AGE_DAYS          = tostring(var.thresholds.min_age_days)
    SNAPSHOT_MAX_AGE_DAYS = tostring(var.thresholds.snapshot_max_age_days)
    STOPPED_MAX_DAYS      = tostring(var.thresholds.stopped_max_days)
    IDLE_WINDOW_DAYS      = tostring(var.thresholds.idle_window_days)
    IDLE_CPU_PERCENT      = tostring(var.thresholds.idle_cpu_percent)
    NAT_IDLE_GB           = tostring(var.thresholds.nat_idle_gb)
  }
}

# ── Code package ─────────────────────────────────────────────────────────────
data "archive_file" "code" {
  type        = "zip"
  source_dir  = local.src_dir
  output_path = "${path.module}/.build/leakhound.zip"
  excludes    = ["**/__pycache__/**"]
}

# ── Report storage (private, encrypted, expires after 90 days) ───────────────
resource "aws_s3_bucket" "reports" {
  bucket        = "${var.name}-reports-${local.account_id}"
  force_destroy = true
}

resource "aws_s3_bucket_public_access_block" "reports" {
  bucket                  = aws_s3_bucket.reports.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_server_side_encryption_configuration" "reports" {
  bucket = aws_s3_bucket.reports.id
  rule {
    apply_server_side_encryption_by_default { sse_algorithm = "AES256" }
  }
}

resource "aws_s3_bucket_versioning" "reports" {
  bucket = aws_s3_bucket.reports.id
  versioning_configuration { status = "Enabled" }
}

resource "aws_s3_bucket_lifecycle_configuration" "reports" {
  bucket = aws_s3_bucket.reports.id
  rule {
    id     = "expire-old-reports"
    status = "Enabled"
    filter { prefix = "reports/" }
    expiration { days = 90 }
    noncurrent_version_expiration { noncurrent_days = 7 }
  }
}

resource "aws_s3_bucket_policy" "reports_tls" {
  bucket = aws_s3_bucket.reports.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Sid       = "DenyInsecureTransport"
      Effect    = "Deny"
      Principal = "*"
      Action    = "s3:*"
      Resource  = [aws_s3_bucket.reports.arn, "${aws_s3_bucket.reports.arn}/*"]
      Condition = { Bool = { "aws:SecureTransport" = "false" } }
    }]
  })
}

# ── Findings history ─────────────────────────────────────────────────────────
resource "aws_dynamodb_table" "findings" {
  name         = "${var.name}-findings"
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "finding_id"

  attribute {
    name = "finding_id"
    type = "S"
  }
  ttl {
    attribute_name = "expires_at"
    enabled        = true
  }
  point_in_time_recovery { enabled = true }
  server_side_encryption { enabled = true }
}

# ── Alerts ───────────────────────────────────────────────────────────────────
resource "aws_sns_topic" "alerts" {
  name              = "${var.name}-alerts"
  kms_master_key_id = "alias/aws/sns"
}

resource "aws_sns_topic_subscription" "email" {
  topic_arn = aws_sns_topic.alerts.arn
  protocol  = "email"
  endpoint  = var.alert_email
}

# ── Secrets ──────────────────────────────────────────────────────────────────
resource "random_password" "approval" {
  length  = 48
  special = false
}

resource "aws_ssm_parameter" "approval_secret" {
  name  = "/${var.name}/approval-secret"
  type  = "SecureString"
  value = random_password.approval.result
}

resource "aws_ssm_parameter" "slack" {
  count = var.slack_webhook_url == "" ? 0 : 1
  name  = "/${var.name}/slack-webhook"
  type  = "SecureString"
  value = var.slack_webhook_url
}

# ── Scanner Lambda ───────────────────────────────────────────────────────────
resource "aws_cloudwatch_log_group" "scanner" {
  name              = "/aws/lambda/${var.name}-scanner"
  retention_in_days = var.log_retention_days
}

resource "aws_lambda_function" "scanner" {
  function_name    = "${var.name}-scanner"
  role             = aws_iam_role.scanner.arn
  runtime          = "python3.12"
  architectures    = ["arm64"]
  handler          = "leakhound.handlers.scan_handler"
  filename         = data.archive_file.code.output_path
  source_code_hash = data.archive_file.code.output_base64sha256
  timeout          = 600
  memory_size      = 512
  tracing_config { mode = "Active" }
  environment { variables = local.common_env }
  depends_on = [aws_cloudwatch_log_group.scanner]
}

# ── Daily schedule ───────────────────────────────────────────────────────────
resource "aws_scheduler_schedule" "daily" {
  name                         = "${var.name}-daily-scan"
  schedule_expression          = var.schedule
  schedule_expression_timezone = var.schedule_timezone
  flexible_time_window { mode = "OFF" }
  target {
    arn      = aws_lambda_function.scanner.arn
    role_arn = aws_iam_role.scheduler.arn
    retry_policy { maximum_retry_attempts = 2 }
  }
}

# ── Approval API (one-click fixes) ───────────────────────────────────────────
resource "aws_cloudwatch_log_group" "approver" {
  name              = "/aws/lambda/${var.name}-approver"
  retention_in_days = var.log_retention_days
}

resource "aws_lambda_function" "approver" {
  function_name    = "${var.name}-approver"
  role             = aws_iam_role.approver.arn
  runtime          = "python3.12"
  architectures    = ["arm64"]
  handler          = "leakhound.handlers.approve_handler"
  filename         = data.archive_file.code.output_path
  source_code_hash = data.archive_file.code.output_base64sha256
  timeout          = 300
  memory_size      = 256
  tracing_config { mode = "Active" }
  environment {
    variables = {
      FINDINGS_TABLE        = aws_dynamodb_table.findings.name
      APPROVAL_SECRET_PARAM = aws_ssm_parameter.approval_secret.name
      DRY_RUN               = tostring(var.dry_run)
    }
  }
  depends_on = [aws_cloudwatch_log_group.approver]
}

resource "aws_apigatewayv2_api" "approvals" {
  name          = "${var.name}-approvals"
  protocol_type = "HTTP"
}

resource "aws_apigatewayv2_integration" "approver" {
  api_id                 = aws_apigatewayv2_api.approvals.id
  integration_type       = "AWS_PROXY"
  integration_uri        = aws_lambda_function.approver.invoke_arn
  payload_format_version = "2.0"
}

resource "aws_apigatewayv2_route" "approve_get" {
  api_id    = aws_apigatewayv2_api.approvals.id
  route_key = "GET /approve"
  target    = "integrations/${aws_apigatewayv2_integration.approver.id}"
}

resource "aws_apigatewayv2_route" "approve_post" {
  api_id    = aws_apigatewayv2_api.approvals.id
  route_key = "POST /approve"
  target    = "integrations/${aws_apigatewayv2_integration.approver.id}"
}

resource "aws_cloudwatch_log_group" "api" {
  name              = "/aws/apigateway/${var.name}-approvals"
  retention_in_days = var.log_retention_days
}

resource "aws_apigatewayv2_stage" "default" {
  api_id      = aws_apigatewayv2_api.approvals.id
  name        = "$default"
  auto_deploy = true
  default_route_settings {
    throttling_burst_limit = 10
    throttling_rate_limit  = 5
  }
  access_log_settings {
    destination_arn = aws_cloudwatch_log_group.api.arn
    format          = jsonencode({ requestId = "$context.requestId", ip = "$context.identity.sourceIp", route = "$context.routeKey", status = "$context.status" })
  }
}

resource "aws_lambda_permission" "api" {
  statement_id  = "AllowApiGateway"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.approver.function_name
  principal     = "apigateway.amazonaws.com"
  source_arn    = "${aws_apigatewayv2_api.approvals.execution_arn}/*/*/approve"
}
