locals {
  ecr_repositories = toset([
    "rag-api",
    "vllm-cpu",
  ])
}

resource "aws_ecr_repository" "repos" {
  for_each = local.ecr_repositories

  name                 = "${var.project_name}/${each.key}"
  image_tag_mutability = "MUTABLE"
  force_delete         = true # Lab convenience: allows destroy even if images exist

  image_scanning_configuration {
    scan_on_push = true
  }
}
