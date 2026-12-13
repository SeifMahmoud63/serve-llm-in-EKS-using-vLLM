locals {
  vllm_namespace       = "llm"
  vllm_service_account = "vllm-s3-sa"
}

# ------------------------------------------------------------------------------
# 1. IRSA for EBS CSI Driver (kube-system:ebs-csi-controller-sa)
# ------------------------------------------------------------------------------
data "aws_iam_policy_document" "ebs_csi_assume" {
  statement {
    effect  = "Allow"
    actions = ["sts:AssumeRoleWithWebIdentity"]

    principals {
      type        = "Federated"
      identifiers = [module.eks.oidc_provider_arn]
    }

    condition {
      test     = "StringEquals"
      variable = "${module.eks.oidc_provider}:sub"
      values   = ["system:serviceaccount:kube-system:ebs-csi-controller-sa"]
    }

    condition {
      test     = "StringEquals"
      variable = "${module.eks.oidc_provider}:aud"
      values   = ["sts.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "ebs_csi" {
  name               = "${var.project_name}-ebs-csi-role"
  assume_role_policy = data.aws_iam_policy_document.ebs_csi_assume.json
}

resource "aws_iam_role_policy_attachment" "ebs_csi" {
  role       = aws_iam_role.ebs_csi.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AmazonEBSCSIDriverPolicy"
}

# ------------------------------------------------------------------------------
# 2. IRSA for vLLM S3 Weights Read (llm:vllm-s3-sa)
# ------------------------------------------------------------------------------
data "aws_iam_policy_document" "vllm_s3_assume" {
  statement {
    effect  = "Allow"
    actions = ["sts:AssumeRoleWithWebIdentity"]

    principals {
      type        = "Federated"
      identifiers = [module.eks.oidc_provider_arn]
    }

    condition {
      test     = "StringEquals"
      variable = "${module.eks.oidc_provider}:sub"
      values   = ["system:serviceaccount:${local.vllm_namespace}:${local.vllm_service_account}"]
    }

    condition {
      test     = "StringEquals"
      variable = "${module.eks.oidc_provider}:aud"
      values   = ["sts.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "vllm_s3" {
  name               = "${var.project_name}-vllm-s3-role"
  assume_role_policy = data.aws_iam_policy_document.vllm_s3_assume.json
}

data "aws_iam_policy_document" "vllm_s3_permissions" {
  statement {
    sid       = "ListWeightsBucket"
    effect    = "Allow"
    actions   = ["s3:ListBucket"]
    resources = [aws_s3_bucket.model_weights.arn]
  }

  statement {
    sid       = "ReadWeightsObjects"
    effect    = "Allow"
    actions   = ["s3:GetObject"]
    resources = ["${aws_s3_bucket.model_weights.arn}/*"]
  }
}

resource "aws_iam_policy" "vllm_s3" {
  name        = "${var.project_name}-vllm-s3-read"
  description = "Allow vLLM pods to read model weights from S3"
  policy      = data.aws_iam_policy_document.vllm_s3_permissions.json
}

resource "aws_iam_role_policy_attachment" "vllm_s3" {
  role       = aws_iam_role.vllm_s3.name
  policy_arn = aws_iam_policy.vllm_s3.arn
}

# ------------------------------------------------------------------------------
# 3. IRSA for Model Uploader Job (llm:model-uploader-sa)
# ------------------------------------------------------------------------------
data "aws_iam_policy_document" "model_uploader_assume" {
  statement {
    effect  = "Allow"
    actions = ["sts:AssumeRoleWithWebIdentity"]

    principals {
      type        = "Federated"
      identifiers = [module.eks.oidc_provider_arn]
    }

    condition {
      test     = "StringEquals"
      variable = "${module.eks.oidc_provider}:sub"
      values   = ["system:serviceaccount:${local.vllm_namespace}:model-uploader-sa"]
    }

    condition {
      test     = "StringEquals"
      variable = "${module.eks.oidc_provider}:aud"
      values   = ["sts.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "model_uploader" {
  name               = "${var.project_name}-model-uploader-role"
  assume_role_policy = data.aws_iam_policy_document.model_uploader_assume.json
}

data "aws_iam_policy_document" "model_uploader_permissions" {
  statement {
    sid       = "ListWeightsBucket"
    effect    = "Allow"
    actions   = ["s3:ListBucket"]
    resources = [aws_s3_bucket.model_weights.arn]
  }

  statement {
    sid       = "WriteWeightsObjects"
    effect    = "Allow"
    actions   = ["s3:PutObject", "s3:GetObject"]
    resources = ["${aws_s3_bucket.model_weights.arn}/*"]
  }
}

resource "aws_iam_policy" "model_uploader" {
  name        = "${var.project_name}-model-uploader-write"
  description = "Allow model uploader Kubernetes Job to write weights to S3"
  policy      = data.aws_iam_policy_document.model_uploader_permissions.json
}

resource "aws_iam_role_policy_attachment" "model_uploader" {
  role       = aws_iam_role.model_uploader.name
  policy_arn = aws_iam_policy.model_uploader.arn
}

# ------------------------------------------------------------------------------
# 4. IRSA for AWS Load Balancer Controller (kube-system:aws-load-balancer-controller)
# ------------------------------------------------------------------------------
data "aws_iam_policy_document" "alb_controller_assume" {
  statement {
    effect  = "Allow"
    actions = ["sts:AssumeRoleWithWebIdentity"]

    principals {
      type        = "Federated"
      identifiers = [module.eks.oidc_provider_arn]
    }

    condition {
      test     = "StringEquals"
      variable = "${module.eks.oidc_provider}:sub"
      values   = ["system:serviceaccount:kube-system:aws-load-balancer-controller"]
    }

    condition {
      test     = "StringEquals"
      variable = "${module.eks.oidc_provider}:aud"
      values   = ["sts.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "alb_controller" {
  name               = "${var.project_name}-alb-controller-role"
  assume_role_policy = data.aws_iam_policy_document.alb_controller_assume.json
}

resource "aws_iam_policy" "alb_controller" {
  name        = "${var.project_name}-alb-controller-policy"
  description = "IAM policy for AWS Load Balancer Controller"
  policy      = file("${path.module}/alb_iam_policy.json")
}

resource "aws_iam_role_policy_attachment" "alb_controller" {
  role       = aws_iam_role.alb_controller.name
  policy_arn = aws_iam_policy.alb_controller.arn
}
