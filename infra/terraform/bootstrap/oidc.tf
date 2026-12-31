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
    { Effect = "Allow", Action = ["ecr:GetAuthorizationToken"], Resource = "*" },
    { Effect = "Allow", Action = ["ecr:DescribeImages", "ecr:BatchGetImage", "ecr:GetDownloadUrlForLayer", "ecr:BatchCheckLayerAvailability", "ecr:InitiateLayerUpload", "ecr:UploadLayerPart", "ecr:CompleteLayerUpload", "ecr:PutImage", "ecr:GetRepositoryPolicy"], Resource = aws_ecr_repository.image.arn },
    { Effect = "Allow", Action = ["lambda:GetFunction", "lambda:GetFunctionConfiguration", "lambda:UpdateFunctionCode"], Resource = local.functions },
    { Effect = "Allow", Action = ["lambda:InvokeFunction"], Resource = local.functions[0] },
    { Effect = "Allow", Action = ["logs:FilterLogEvents"], Resource = [for name in ["application", "data-access"] : "arn:aws:logs:ap-southeast-1:${local.account}:log-group:/aws/lambda/ai-mvp-${name}-staging:*"] }
  ] })
}
output "role" { value = aws_iam_role.deploy.arn }
