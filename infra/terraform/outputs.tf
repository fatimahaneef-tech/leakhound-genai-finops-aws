output "scanner_function" {
  value = aws_lambda_function.scanner.function_name
}

output "approval_api_url" {
  value = aws_apigatewayv2_api.approvals.api_endpoint
}

output "reports_bucket" {
  value = aws_s3_bucket.reports.bucket
}

output "findings_table" {
  value = aws_dynamodb_table.findings.name
}

output "run_now" {
  description = "Run a scan right now instead of waiting for the schedule."
  value       = "aws lambda invoke --function-name ${aws_lambda_function.scanner.function_name} --region ${var.region} --cli-read-timeout 900 out.json && cat out.json"
}
