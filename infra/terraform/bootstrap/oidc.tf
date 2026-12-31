variable "boundary_arn" {
  description = "Required account-approved staging permissions boundary"
  type        = string
}
resource "aws_iam_openid_connect_provider" "github" {
  url            = "https://token.actions.githubusercontent.com"
  client_id_list = ["sts.amazonaws.com"]
}
resource "aws_iam_role" "deploy" {
  name                 = "ai-mvp-staging-release"
  permissions_boundary = var.boundary_arn
  assume_role_policy   = jsonencode({ Version = "2012-10-17", Statement = [{ Effect = "Allow", Principal = { Federated = aws_iam_openid_connect_provider.github.arn }, Action = "sts:AssumeRoleWithWebIdentity", Condition = { StringEquals = { "token.actions.githubusercontent.com:aud" = "sts.amazonaws.com", "token.actions.githubusercontent.com:sub" = "repo:hminhquan@80296224/hminhquan-ai-engineering-learning@1464868461:environment:staging" } } }] })
}
locals {
  account   = data.aws_caller_identity.me.account_id
  functions = [for name in ["application", "data-access"] : "arn:aws:lambda:ap-southeast-1:${local.account}:function:ai-mvp-${name}-staging"]
}
resource "aws_iam_role_policy" "deploy" {
  role = aws_iam_role.deploy.id
  policy = jsonencode({ Version = "2012-10-17", Statement = [
    { Effect = "Allow", Action = ["s3:ListBucket"], Resource = aws_s3_bucket.state.arn },
    { Effect = "Allow", Action = ["s3:GetObject", "s3:PutObject"], Resource = ["${aws_s3_bucket.state.arn}/staging.tfstate", "${aws_s3_bucket.state.arn}/staging.tfstate.tflock"] },
    { Effect = "Allow", Action = ["s3:DeleteObject"], Resource = "${aws_s3_bucket.state.arn}/staging.tfstate.tflock" },
    { Effect = "Allow", Action = ["ecr:GetAuthorizationToken", "ec2:Describe*", "rds:Describe*", "rds:ListTagsForResource", "logs:DescribeLogGroups", "logs:ListTagsForResource", "logs:ListTagsLogGroup"], Resource = "*" },
    { Effect = "Allow", Action = ["ecr:Describe*", "ecr:ListTagsForResource", "ecr:BatchGetImage", "ecr:GetDownloadUrlForLayer", "ecr:BatchCheckLayerAvailability", "ecr:InitiateLayerUpload", "ecr:UploadLayerPart", "ecr:CompleteLayerUpload", "ecr:PutImage", "ecr:GetRepositoryPolicy"], Resource = aws_ecr_repository.image.arn },
    { Effect = "Allow", Action = ["iam:GetRole", "iam:GetRolePolicy", "iam:ListRolePolicies", "iam:ListAttachedRolePolicies", "iam:ListInstanceProfilesForRole"], Resource = "arn:aws:iam::${local.account}:role/ai-mvp-*-staging" },
    { Effect = "Allow", Action = ["lambda:Get*", "lambda:List*", "lambda:UpdateFunctionCode", "lambda:InvokeFunction"], Resource = local.functions },
    { Effect = "Allow", Action = ["logs:FilterLogEvents"], Resource = "arn:aws:logs:ap-southeast-1:${local.account}:log-group:/aws/lambda/ai-mvp-*-staging:*" },
    { Effect = "Allow", Action = ["ssm:GetParameter", "ssm:ListTagsForResource"], Resource = "arn:aws:ssm:ap-southeast-1:${local.account}:parameter/ai-mvp/staging/runtime" },
    { Effect = "Allow", Action = ["apigateway:GET"], Resource = "arn:aws:apigateway:ap-southeast-1::/apis/*" }
  ] })
}
output "role" { value = aws_iam_role.deploy.arn }
