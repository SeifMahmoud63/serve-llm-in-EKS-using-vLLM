resource "random_id" "bucket_suffix" {
  byte_length = 4
}

resource "aws_s3_bucket" "model_weights" {
  bucket        = "${var.project_name}-weights-${random_id.bucket_suffix.hex}"
  force_destroy = true # Allows terraform destroy to remove the bucket even if it contains weights
}

resource "aws_s3_bucket_public_access_block" "model_weights" {
  bucket = aws_s3_bucket.model_weights.id

  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}
