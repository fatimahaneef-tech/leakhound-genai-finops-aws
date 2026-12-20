provider "aws" {
  region = var.region
  default_tags {
    tags = {
      project    = "leakhound"
      managed-by = "terraform"
      owner      = var.owner
    }
  }
}

data "aws_caller_identity" "current" {}
data "aws_partition" "current" {}
