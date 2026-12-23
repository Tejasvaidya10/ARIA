data "aws_iam_policy_document" "assume_lambda" {
  statement {
    actions = ["sts:AssumeRole"]

    principals {
      type        = "Service"
      identifiers = ["lambda.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "intake" {
  name               = "aria-intake"
  assume_role_policy = data.aws_iam_policy_document.assume_lambda.json
}

# Write new submissions and its own logs. It can't read, list or delete.
data "aws_iam_policy_document" "intake" {
  statement {
    actions   = ["s3:PutObject"]
    resources = ["${aws_s3_bucket.submissions.arn}/submissions/*"]
  }

  statement {
    actions   = ["logs:CreateLogStream", "logs:PutLogEvents"]
    resources = ["${aws_cloudwatch_log_group.intake.arn}:*"]
  }
}

resource "aws_iam_role_policy" "intake" {
  name   = "aria-intake"
  role   = aws_iam_role.intake.id
  policy = data.aws_iam_policy_document.intake.json
}
