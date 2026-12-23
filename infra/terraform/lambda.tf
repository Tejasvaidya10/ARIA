locals {
  function_name = "aria-intake"
}

data "archive_file" "intake" {
  type        = "zip"
  source_file = "${path.module}/../intake/handler.py"
  output_path = "${path.module}/.terraform/intake.zip"
}

resource "aws_cloudwatch_log_group" "intake" {
  name              = "/aws/lambda/${local.function_name}"
  retention_in_days = 7
}

resource "aws_lambda_function" "intake" {
  function_name    = local.function_name
  role             = aws_iam_role.intake.arn
  runtime          = "python3.12"
  handler          = "handler.handler"
  filename         = data.archive_file.intake.output_path
  source_code_hash = data.archive_file.intake.output_base64sha256
  memory_size      = 128
  timeout          = 10

  environment {
    variables = {
      SUBMISSIONS_BUCKET = aws_s3_bucket.submissions.bucket
    }
  }

  depends_on = [aws_cloudwatch_log_group.intake, aws_iam_role_policy.intake]
}

resource "aws_lambda_permission" "api" {
  statement_id  = "AllowIntakeApi"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.intake.function_name
  principal     = "apigateway.amazonaws.com"
  source_arn    = "${aws_api_gateway_rest_api.intake.execution_arn}/*/POST/submissions"
}
