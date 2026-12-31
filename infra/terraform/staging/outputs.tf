output "url" { value = aws_apigatewayv2_api.http.api_endpoint }
output "repository" { value = data.aws_ecr_repository.image.repository_url }
output "functions" { value = local.names }
output "logs" { value = concat(values(aws_cloudwatch_log_group.logs)[*].name, [aws_cloudwatch_log_group.gateway.name]) }
