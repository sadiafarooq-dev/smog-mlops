#!/usr/bin/env bash
# Run by GitHub Actions: put the new image on Lambda and make it public.
set -euo pipefail
export AWS_PAGER=""
IMAGE="$1"
APP="smog-forecast"
ACCOUNT=$(aws sts get-caller-identity --query Account --output text)
BUCKET="smog-mlops-$ACCOUNT"
ARN="arn:aws:lambda:$AWS_REGION:$ACCOUNT:function:$APP"

if aws lambda get-function --function-name "$APP" > /dev/null 2>&1; then
  echo "Updating the website"
  aws lambda update-function-code --function-name "$APP" --image-uri "$IMAGE" > /dev/null
  aws lambda wait function-updated-v2 --function-name "$APP"
else
  echo "Creating the website"
  aws lambda create-function --function-name "$APP" --package-type Image \
    --code "ImageUri=$IMAGE" --role "arn:aws:iam::$ACCOUNT:role/$APP-lambda" \
    --memory-size 2048 --timeout 150 --environment "Variables={BUCKET=$BUCKET}" > /dev/null
  aws lambda wait function-active-v2 --function-name "$APP"
fi

aws lambda update-function-configuration --function-name "$APP" \
  --memory-size 2048 --timeout 150 > /dev/null
aws lambda wait function-updated-v2 --function-name "$APP"

aws lambda get-function-url-config --function-name "$APP" > /dev/null 2>&1 || \
  aws lambda create-function-url-config --function-name "$APP" --auth-type NONE > /dev/null

# Each permission is added once. "Already exists" is fine, anything else is an error.
allow() {
  local out
  if ! out=$(aws lambda add-permission --function-name "$APP" "$@" 2>&1); then
    [[ "$out" == *ResourceConflictException* ]] || { echo "$out"; exit 1; }
  fi
}
allow --statement-id public-url --action lambda:InvokeFunctionUrl \
  --principal "*" --function-url-auth-type NONE
allow --statement-id public-invoke --action lambda:InvokeFunction \
  --principal "*" --invoked-via-function-url

RULE=$(aws events put-rule --name "$APP-hourly" --schedule-expression "rate(1 hour)" \
  --query RuleArn --output text)
allow --statement-id hourly --action lambda:InvokeFunction \
  --principal events.amazonaws.com --source-arn "$RULE"
aws events put-targets --rule "$APP-hourly" --targets "Id=1,Arn=$ARN" > /dev/null

URL=$(aws lambda get-function-url-config --function-name "$APP" --query FunctionUrl --output text)
URL="${URL%/}/"
echo "url=$URL" >> "${GITHUB_OUTPUT:-/dev/stdout}"
