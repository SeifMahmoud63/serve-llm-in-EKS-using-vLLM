output "aws_region" {
  description = "AWS region"
  value       = var.aws_region
}

output "eks_cluster_name" {
  description = "EKS cluster name"
  value       = module.eks.cluster_name
}

output "eks_cluster_endpoint" {
  description = "EKS control plane endpoint"
  value       = module.eks.cluster_endpoint
}

output "configure_kubectl" {
  description = "Command to configure kubectl for this cluster"
  value       = "aws eks update-kubeconfig --region ${var.aws_region} --name ${module.eks.cluster_name}"
}

output "s3_weights_bucket" {
  description = "S3 bucket name for LLM weights"
  value       = aws_s3_bucket.model_weights.bucket
}

output "ecr_repository_urls" {
  description = "ECR repository URLs"
  value       = { for k, repo in aws_ecr_repository.repos : k => repo.repository_url }
}

output "oidc_provider_arn" {
  description = "EKS OIDC Provider ARN"
  value       = module.eks.oidc_provider_arn
}

output "ebs_csi_role_arn" {
  description = "IAM Role ARN for EBS CSI Driver"
  value       = aws_iam_role.ebs_csi.arn
}

output "vllm_s3_role_arn" {
  description = "IAM Role ARN for vLLM S3 access (ServiceAccount llm:vllm-s3-sa)"
  value       = aws_iam_role.vllm_s3.arn
}

output "model_uploader_role_arn" {
  description = "IAM Role ARN for model uploader Job (ServiceAccount llm:model-uploader-sa)"
  value       = aws_iam_role.model_uploader.arn
}

output "alb_controller_role_arn" {
  description = "IAM Role ARN for AWS Load Balancer Controller"
  value       = aws_iam_role.alb_controller.arn
}
