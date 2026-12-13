variable "aws_region" {
  description = "AWS region to deploy the lab infrastructure into"
  type        = string
  default     = "us-east-1"
}

variable "project_name" {
  description = "Base name used for EKS cluster, VPC, S3, and ECR resources"
  type        = string
  default     = "llm-rag-eks"
}

variable "cluster_version" {
  description = "Kubernetes version for EKS"
  type        = string
  default     = "1.32"
}

variable "vpc_cidr" {
  description = "CIDR block for the VPC"
  type        = string
  default     = "10.0.0.0/16"
}

variable "node_instance_type" {
  description = "EC2 instance type for the EKS managed node group"
  type        = string
  default     = "m7i-flex.large"
}

variable "node_capacity_type" {
  description = "Capacity type for EKS nodes: ON_DEMAND or SPOT"
  type        = string
  default     = "ON_DEMAND"
}

variable "node_min_size" {
  description = "Minimum number of worker nodes"
  type        = number
  default     = 1
}

variable "node_max_size" {
  description = "Maximum number of worker nodes"
  type        = number
  default     = 4
}

variable "node_desired_size" {
  description = "Desired number of worker nodes"
  type        = number
  default     = 3
}
