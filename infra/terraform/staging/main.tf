data "aws_caller_identity" "me" {}
data "aws_ecr_repository" "image" { name = "ai-mvp-staging" }
data "aws_ecr_image" "release" {
  repository_name = data.aws_ecr_repository.image.name
  image_digest    = var.digest
}
locals {
  names   = { application = "ai-mvp-application-staging", data = "ai-mvp-data-access-staging" }
  account = data.aws_caller_identity.me.account_id
}
resource "aws_vpc" "main" {
  tags                 = { Deployment = "ai-mvp-staging" }
  cidr_block           = "10.71.0.0/16"
  enable_dns_hostnames = true
}
resource "aws_subnet" "private" {
  tags                    = { Deployment = "ai-mvp-staging" }
  count                   = 2
  vpc_id                  = aws_vpc.main.id
  availability_zone       = ["ap-southeast-1a", "ap-southeast-1b"][count.index]
  cidr_block              = cidrsubnet(aws_vpc.main.cidr_block, 8, count.index)
  map_public_ip_on_launch = false
}
resource "aws_security_group" "sg" {
  tags        = { Deployment = "ai-mvp-staging" }
  for_each    = toset(["db", "data"])
  name        = "mvp-staging-${each.key}"
  description = "Isolated staging ${each.key}"
  vpc_id      = aws_vpc.main.id
}
resource "aws_vpc_security_group_ingress_rule" "db" {
  security_group_id            = aws_security_group.sg["db"].id
  referenced_security_group_id = aws_security_group.sg["data"].id
  ip_protocol                  = "tcp"
  from_port                    = 5432
  to_port                      = 5432
  description                  = "Postgres from private function"
}
resource "aws_vpc_security_group_egress_rule" "data" {
  security_group_id            = aws_security_group.sg["data"].id
  referenced_security_group_id = aws_security_group.sg["db"].id
  ip_protocol                  = "tcp"
  from_port                    = 5432
  to_port                      = 5432
  description                  = "Postgres only"
}
resource "aws_db_subnet_group" "db" {
  name       = "mvp-staging"
  subnet_ids = aws_subnet.private[*].id
}
resource "aws_db_instance" "db" {
  identifier                          = "ai-mvp-staging"
  db_name                             = "mvp"
  username                            = "bootstrap"
  password_wo                         = var.master
  password_wo_version                 = var.revision
  engine                              = "postgres"
  engine_version                      = "16"
  instance_class                      = "db.t4g.small"
  storage_type                        = "gp3"
  allocated_storage                   = 20
  storage_encrypted                   = true
  publicly_accessible                 = false
  multi_az                            = false
  iam_database_authentication_enabled = true
  db_subnet_group_name                = aws_db_subnet_group.db.name
  vpc_security_group_ids              = [aws_security_group.sg["db"].id]
  backup_retention_period             = 1
  skip_final_snapshot                 = false
  final_snapshot_identifier           = "mvp-staging-final-${var.revision}"
  deletion_protection                 = true
}
resource "aws_ssm_parameter" "config" {
  name             = "/ai-mvp/staging/runtime"
  type             = "SecureString"
  value_wo         = var.settings
  value_wo_version = var.revision
}
resource "aws_cloudwatch_log_group" "logs" {
  for_each          = local.names
  name              = "/aws/lambda/${each.value}"
  retention_in_days = 7
}
resource "aws_iam_role" "runtime" {
  for_each             = local.names
  name                 = each.value
  permissions_boundary = "arn:aws:iam::${local.account}:policy/AI-MVP-Staging-${title(each.key)}Boundary"
  assume_role_policy   = jsonencode({ Version = "2012-10-17", Statement = [{ Effect = "Allow", Principal = { Service = "lambda.amazonaws.com" }, Action = "sts:AssumeRole" }] })
}
resource "aws_iam_role_policy" "runtime" {
  for_each = local.names
  role     = aws_iam_role.runtime[each.key].id
  policy = jsonencode({ Version = "2012-10-17", Statement = concat([
    { Effect = "Allow", Action = ["logs:CreateLogStream", "logs:PutLogEvents"], Resource = "${aws_cloudwatch_log_group.logs[each.key].arn}:*" }
    ], each.key == "application" ? [
    { Effect = "Allow", Action = ["lambda:InvokeFunction"], Resource = "arn:aws:lambda:ap-southeast-1:${local.account}:function:${local.names.data}" },
    { Effect = "Allow", Action = ["ssm:GetParameter"], Resource = aws_ssm_parameter.config.arn }
    ] : [
    { Effect = "Allow", Action = ["rds-db:connect"], Resource = "arn:aws:rds-db:ap-southeast-1:${local.account}:dbuser:${aws_db_instance.db.resource_id}/mvp" },
    { Effect = "Allow", Action = ["ec2:CreateNetworkInterface", "ec2:DescribeNetworkInterfaces", "ec2:DescribeSubnets", "ec2:DeleteNetworkInterface", "ec2:AssignPrivateIpAddresses", "ec2:UnassignPrivateIpAddresses"], Resource = "*" }
  ]) })
}
resource "aws_lambda_function" "fn" {
  for_each                       = local.names
  function_name                  = each.value
  role                           = aws_iam_role.runtime[each.key].arn
  package_type                   = "Image"
  image_uri                      = "${data.aws_ecr_repository.image.repository_url}@${data.aws_ecr_image.release.image_digest}"
  memory_size                    = 1024
  timeout                        = each.key == "data" ? 7 : 26
  reserved_concurrent_executions = var.reserve_concurrency ? (each.key == "data" ? 4 : 3) : -1
  image_config { command = [each.key == "data" ? "app.w07.data.handler" : "app.w07.api.handler"] }
  environment {
    variables = merge({ ENV = "staging" }, each.key == "data" ? { DB_HOST = aws_db_instance.db.address } : { PARAM = aws_ssm_parameter.config.name, DATA_FUNCTION = local.names.data })
  }
  dynamic "vpc_config" {
    for_each = each.key == "data" ? [1] : []
    content {
      subnet_ids         = aws_subnet.private[*].id
      security_group_ids = [aws_security_group.sg["data"].id]
    }
  }
  depends_on = [aws_iam_role_policy.runtime]
}
resource "aws_apigatewayv2_api" "http" {
  name          = "ai-mvp-staging"
  protocol_type = "HTTP"
}
resource "aws_apigatewayv2_integration" "app" {
  api_id                 = aws_apigatewayv2_api.http.id
  integration_type       = "AWS_PROXY"
  integration_uri        = aws_lambda_function.fn["application"].invoke_arn
  payload_format_version = "2.0"
  timeout_milliseconds   = 29000
}
resource "aws_apigatewayv2_route" "app" {
  api_id    = aws_apigatewayv2_api.http.id
  route_key = "$default"
  target    = "integrations/${aws_apigatewayv2_integration.app.id}"
}
resource "aws_cloudwatch_log_group" "gateway" {
  name              = "/aws/apigateway/ai-mvp-staging"
  retention_in_days = 7
}
resource "aws_apigatewayv2_stage" "stage" {
  access_log_settings {
    destination_arn = aws_cloudwatch_log_group.gateway.arn
    format          = jsonencode({ request_id = "$context.requestId", status = "$context.status", latency_ms = "$context.responseLatency", route = "$context.routeKey" })
  }
  api_id      = aws_apigatewayv2_api.http.id
  name        = "$default"
  auto_deploy = true
  default_route_settings {
    throttling_burst_limit = 5
    throttling_rate_limit  = 2
  }
}
resource "aws_lambda_permission" "gateway" {
  action        = "lambda:InvokeFunction"
  function_name = local.names.application
  principal     = "apigateway.amazonaws.com"
  source_arn    = "${aws_apigatewayv2_api.http.execution_arn}/*/*"
  depends_on    = [aws_lambda_function.fn]
}
