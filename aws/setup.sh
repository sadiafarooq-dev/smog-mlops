#!/usr/bin/env bash
# Run ONCE in AWS CloudShell. Safe to run again.
# Creates: a private bucket, an image store, and two roles with small permissions.
# GitHub logs in with a short-lived token, so no AWS password is stored anywhere.
set -euo pipefail

OWNER="sadiafarooq-dev"
REPO="smog-mlops"
APP="smog-forecast"
REGION="${AWS_REGION:-ap-southeast-2}"
export AWS_REGION="$REGION" AWS_DEFAULT_REGION="$REGION" AWS_PAGER=""
ACCOUNT=$(aws sts get-caller-identity --query Account --output text)
BUCKET="smog-mlops-$ACCOUNT"
TMP=$(mktemp -d)

echo "1/5 Private bucket for models and predictions"
aws s3api head-bucket --bucket "$BUCKET" 2>/dev/null || \
  aws s3api create-bucket --bucket "$BUCKET" \
    --create-bucket-configuration "LocationConstraint=$REGION" > /dev/null
aws s3api put-public-access-block --bucket "$BUCKET" --public-access-block-configuration \
  BlockPublicAcls=true,IgnorePublicAcls=true,BlockPublicPolicy=true,RestrictPublicBuckets=true

echo "2/5 Store for the website image (keeps only the newest 2)"
aws ecr describe-repositories --repository-names "$APP" > /dev/null 2>&1 || \
  aws ecr create-repository --repository-name "$APP" > /dev/null
aws ecr put-lifecycle-policy --repository-name "$APP" --lifecycle-policy-text \
  '{"rules":[{"rulePriority":1,"selection":{"tagStatus":"any","countType":"imageCountMoreThan","countNumber":2},"action":{"type":"expire"}}]}' > /dev/null

echo "3/5 Role for the website"
cat > "$TMP/lambda-trust.json" <<JSON
{"Version":"2012-10-17","Statement":[{"Effect":"Allow","Principal":{"Service":"lambda.amazonaws.com"},"Action":"sts:AssumeRole"}]}
JSON
aws iam get-role --role-name "$APP-lambda" > /dev/null 2>&1 || \
  aws iam create-role --role-name "$APP-lambda" \
    --assume-role-policy-document "file://$TMP/lambda-trust.json" > /dev/null
cat > "$TMP/lambda.json" <<JSON
{"Version":"2012-10-17","Statement":[
 {"Effect":"Allow","Action":["logs:CreateLogGroup","logs:CreateLogStream","logs:PutLogEvents"],"Resource":"arn:aws:logs:$REGION:$ACCOUNT:*"},
 {"Effect":"Allow","Action":["s3:GetObject"],"Resource":"arn:aws:s3:::$BUCKET/*"},
 {"Effect":"Allow","Action":["s3:PutObject"],"Resource":"arn:aws:s3:::$BUCKET/predictions/*"},
 {"Effect":"Allow","Action":["s3:ListBucket"],"Resource":"arn:aws:s3:::$BUCKET"}]}
JSON
aws iam put-role-policy --role-name "$APP-lambda" --policy-name app \
  --policy-document "file://$TMP/lambda.json"

echo "4/5 Let GitHub log in without a password"
PROVIDER="arn:aws:iam::$ACCOUNT:oidc-provider/token.actions.githubusercontent.com"
aws iam get-open-id-connect-provider --open-id-connect-provider-arn "$PROVIDER" > /dev/null 2>&1 || \
  aws iam create-open-id-connect-provider --url https://token.actions.githubusercontent.com \
    --client-id-list sts.amazonaws.com > /dev/null

echo "5/5 Role for GitHub (only this repository, only the main branch)"
# New repositories have ID numbers in their name, older ones do not. Both are listed.
cat > "$TMP/github-trust.json" <<JSON
{"Version":"2012-10-17","Statement":[{"Effect":"Allow",
 "Principal":{"Federated":"$PROVIDER"},"Action":"sts:AssumeRoleWithWebIdentity",
 "Condition":{
  "StringEquals":{"token.actions.githubusercontent.com:aud":"sts.amazonaws.com"},
  "StringLike":{"token.actions.githubusercontent.com:sub":[
   "repo:$OWNER/$REPO:ref:refs/heads/main",
   "repo:$OWNER@*/$REPO@*:ref:refs/heads/main"]}}}]}
JSON
if aws iam get-role --role-name "$APP-github" > /dev/null 2>&1; then
  aws iam update-assume-role-policy --role-name "$APP-github" \
    --policy-document "file://$TMP/github-trust.json"
else
  aws iam create-role --role-name "$APP-github" \
    --assume-role-policy-document "file://$TMP/github-trust.json" > /dev/null
fi
cat > "$TMP/github.json" <<JSON
{"Version":"2012-10-17","Statement":[
 {"Effect":"Allow","Action":"ecr:GetAuthorizationToken","Resource":"*"},
 {"Effect":"Allow","Action":["ecr:BatchCheckLayerAvailability","ecr:BatchGetImage","ecr:GetDownloadUrlForLayer","ecr:InitiateLayerUpload","ecr:UploadLayerPart","ecr:CompleteLayerUpload","ecr:PutImage","ecr:DescribeImages","ecr:GetRepositoryPolicy","ecr:SetRepositoryPolicy"],"Resource":"arn:aws:ecr:$REGION:$ACCOUNT:repository/$APP"},
 {"Effect":"Allow","Action":"lambda:*","Resource":["arn:aws:lambda:$REGION:$ACCOUNT:function:$APP","arn:aws:lambda:$REGION:$ACCOUNT:function:$APP:*"]},
 {"Effect":"Allow","Action":"iam:PassRole","Resource":"arn:aws:iam::$ACCOUNT:role/$APP-lambda","Condition":{"StringEquals":{"iam:PassedToService":"lambda.amazonaws.com"}}},
 {"Effect":"Allow","Action":["events:PutRule","events:PutTargets","events:DescribeRule"],"Resource":"arn:aws:events:$REGION:$ACCOUNT:rule/$APP-hourly"},
 {"Effect":"Allow","Action":["s3:PutObject","s3:GetObject"],"Resource":"arn:aws:s3:::$BUCKET/models/*"},
 {"Effect":"Allow","Action":"s3:ListBucket","Resource":"arn:aws:s3:::$BUCKET"}]}
JSON
aws iam put-role-policy --role-name "$APP-github" --policy-name deploy \
  --policy-document "file://$TMP/github.json"
rm -rf "$TMP"

echo
echo "DONE. In GitHub, add this secret:"
echo "  Name:   AWS_ROLE_ARN"
echo "  Secret: arn:aws:iam::$ACCOUNT:role/$APP-github"
