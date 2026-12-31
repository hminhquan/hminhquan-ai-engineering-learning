data "aws_caller_identity" "me" {}
resource "aws_s3_bucket" "state" {
  bucket = "ai-mvp-state-${data.aws_caller_identity.me.account_id}-ap-southeast-1"
  lifecycle { prevent_destroy = true }
}
resource "aws_s3_bucket_public_access_block" "state" {
  bucket                  = aws_s3_bucket.state.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}
resource "aws_s3_bucket_versioning" "state" {
  bucket = aws_s3_bucket.state.id
  versioning_configuration { status = "Enabled" }
}
resource "aws_s3_bucket_server_side_encryption_configuration" "state" {
  bucket = aws_s3_bucket.state.id
  rule {
    apply_server_side_encryption_by_default { sse_algorithm = "AES256" }
  }
}
resource "aws_ecr_repository" "image" {
  name                 = "ai-mvp-staging"
  image_tag_mutability = "IMMUTABLE"
  image_scanning_configuration { scan_on_push = true }
  encryption_configuration { encryption_type = "AES256" }
}
resource "aws_ecr_lifecycle_policy" "limit" {
  repository = aws_ecr_repository.image.name
  policy     = jsonencode({ rules = [{ rulePriority = 1, description = "Keep ten recent images", selection = { tagStatus = "any", countType = "imageCountMoreThan", countNumber = 10 }, action = { type = "expire" } }] })
}
output "bucket" { value = aws_s3_bucket.state.id }
output "repository" { value = aws_ecr_repository.image.repository_url }
