variable "name" {
  description = "Prefix for every resource name."
  type        = string
  default     = "leakhound"
}

variable "region" {
  description = "Region where LeakHound itself runs."
  type        = string
  default     = "us-east-1"
}

variable "owner" {
  description = "Value of the owner tag on LeakHound's own resources."
  type        = string
  default     = "platform-team"
}

variable "scan_regions" {
  description = "Regions to scan for leaks."
  type        = list(string)
  default     = ["us-east-1", "us-west-2", "eu-west-1"]
}

variable "alert_email" {
  description = "Email that receives the daily report. AWS sends a confirmation email first."
  type        = string
}

variable "schedule" {
  description = "When the scan runs (EventBridge Scheduler cron, in schedule_timezone)."
  type        = string
  default     = "cron(0 7 ? * MON-FRI *)"
}

variable "schedule_timezone" {
  type    = string
  default = "UTC"
}

variable "dry_run" {
  description = "true = approved fixes are only simulated. Set false when you trust it."
  type        = bool
  default     = true
}

variable "bedrock_model_id" {
  description = "Bedrock model or inference profile for the AI summary (for example a Claude Haiku inference profile enabled in your account). Empty = built-in summary."
  type        = string
  default     = ""
}

variable "bedrock_region" {
  type    = string
  default = "us-east-1"
}

variable "enable_cost_explorer" {
  description = "Daily spend anomaly check. Each Cost Explorer call costs $0.01."
  type        = bool
  default     = true
}

variable "slack_webhook_url" {
  description = "Optional Slack incoming webhook. Stored encrypted in SSM."
  type        = string
  default     = ""
  sensitive   = true
}

variable "monthly_budget_usd" {
  description = "Optional AWS Budget for the whole account; alerts at 80% forecast and 100% actual. 0 = off."
  type        = number
  default     = 0
}

variable "thresholds" {
  description = "Detector thresholds."
  type = object({
    min_age_days          = number
    snapshot_max_age_days = number
    stopped_max_days      = number
    idle_window_days      = number
    idle_cpu_percent      = number
    nat_idle_gb           = number
  })
  default = {
    min_age_days          = 1
    snapshot_max_age_days = 90
    stopped_max_days      = 7
    idle_window_days      = 7
    idle_cpu_percent      = 5
    nat_idle_gb           = 1
  }
}

variable "log_retention_days" {
  type    = number
  default = 30
}
