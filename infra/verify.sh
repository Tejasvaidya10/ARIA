#!/usr/bin/env bash
# Clean start: LocalStack up, terraform apply, send one submission, find it in S3.
# Leave everything running with KEEP=1.
set -euo pipefail
cd "$(dirname "$0")"

tf() { docker compose run --rm -T terraform "$@"; }
aws_local() { docker compose exec -T localstack awslocal "$@"; }
cleanup() {
    [ -n "${KEEP:-}" ] || docker compose down -v >/dev/null 2>&1
}
trap cleanup EXIT

docker compose down -v >/dev/null 2>&1
rm -f terraform/terraform.tfstate terraform/terraform.tfstate.backup
docker compose up -d --wait localstack
tf init -input=false >/dev/null
tf apply -auto-approve -input=false | tail -8

url=$(tf output -raw submissions_url)
bucket=$(tf output -raw bucket)

send() {
    docker compose exec -T localstack curl -s -w '\n%{http_code}' -X POST "$url" \
        -H 'Content-Type: application/json' -d "$1"
}

echo "valid submission:"
reply=$(send '{"entity_summary": {"PERIL": ["fire"]}, "full_text": "Kitchen fire."}')
echo "$reply"
id=$(head -1 <<<"$reply" | sed -E 's/.*"submission_id": "([^"]+)".*/\1/')

echo "invalid submission:"
bad=$(send '{"entity_summary": {}}')
echo "$bad"

echo "in the bucket:"
keys=$(aws_local s3 ls "s3://$bucket/submissions/" --recursive)
echo "$keys"

grep -q "$id.json" <<<"$keys" || { echo "submission did not reach S3"; exit 1; }
[ "$(tail -1 <<<"$bad")" = 422 ] || { echo "invalid submission was not rejected"; exit 1; }
[ "$(wc -l <<<"$keys")" -eq 1 ] || { echo "expected exactly one object"; exit 1; }
echo "ok"
