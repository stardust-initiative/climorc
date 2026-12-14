# Bootstrapping a new AWS account

`aws/terraform/bootstrap-account-access.tf` gives a fresh AWS account its two ways in:
a role GitHub Actions can assume, and an admin login for people. You run it once, by
hand, with the account's initial administrator credentials, before anything else in
climorc touches the account. It is not part of `climorc tf`, because it grants
account-wide administrator access and should never be one command away.

Skip it if your account already has SSO and a CI role. climorc needs neither: it
uses whatever AWS profile you give it (`CLIMORC_AWS_DEFAULT_PROFILE`).

## What it creates

| Resource | What it is |
|---|---|
| OIDC provider `token.actions.githubusercontent.com` | lets GitHub Actions exchange its token for AWS credentials |
| IAM role `terraform-runner-role` + `AdministratorAccess` | the role your workflows assume; trusts only the `github_actions_sub` you set |
| Identity Center permission set `SuperAdmin` + `AdministratorAccess` | the admin role people sign in to |
| Identity Center user (`admin_user_name`) assigned to this account | the first human admin; AWS emails an invite to `admin_email` |

## Before you run it

1. **Enable IAM Identity Center** in the console. Terraform cannot create the
   instance; it looks up the existing one, in the region you set as `aws_region`.
2. **Check for an existing GitHub OIDC provider.** An account has at most one per URL,
   and creating a second fails. If `aws iam list-open-id-connect-providers` lists
   `token.actions.githubusercontent.com`, import it after `init` (step 3 below):

   ```bash
   terraform import aws_iam_openid_connect_provider.github \
     arn:aws:iam::<account-id>:oidc-provider/token.actions.githubusercontent.com
   ```

3. **Decide what may assume the role.** `github_actions_sub` is matched against the
   workflow's OIDC subject, which looks like `repo:<org>/<repo>:<context>`. Grant
   administrator access as narrowly as you can:

   | Value | Who can assume the role |
   |---|---|
   | `repo:acme/infra:environment:production` | jobs that use the `production` environment (recommended, add required reviewers to the environment) |
   | `repo:acme/infra:ref:refs/heads/main` | any workflow running on `main` |
   | `repo:acme/infra:*` | any workflow in the repo, including on pull-request branches (avoid) |

   The subject carries the repo's *current* name. Renaming the repo breaks the trust
   until you update this value and apply again.

## Run it

Copy the file out of climorc so its state and inputs live somewhere you keep, not in
climorc's tree:

```bash
mkdir -p ~/acme-aws-bootstrap && cd ~/acme-aws-bootstrap
cp <climorc checkout>/aws/terraform/bootstrap-account-access.tf .
cat > terraform.tfvars <<'EOF'
aws_region         = "<region of your Identity Center instance>"
github_actions_sub = "repo:acme/infra:environment:production"
admin_email        = "admin@example.com"
admin_user_name    = "AdminOps"
EOF

export AWS_PROFILE=<the account's initial admin profile>
terraform init
terraform plan
terraform apply
```

Accept the email invite, then sign in through the Identity Center portal and pick
`SuperAdmin`. Set that up as your climorc profile with `aws configure sso`
([aws/README.md](../aws/README.md)).

## Keep the state

The file has **no backend**, on purpose: it runs before any state bucket need exist.
Its state is the `terraform.tfstate` beside it. Losing that file does not delete
anything in AWS, but Terraform no longer knows it manages these resources. The next
`apply` would try to create them again and fail on the duplicates.

Once your `{prefix}-tfstate` bucket exists (climorc never creates it; see
[QUICKSTART step 3](../QUICKSTART.md#3-bootstrap-each-cloud-account-one-time)), move the state there:

```bash
cat > backend.tf <<'EOF'
terraform {
  backend "s3" {
    bucket = "acme-tfstate"
    key    = "aws/account-bootstrap/terraform.tfstate"
    region = "<the state bucket's region>"
  }
}
EOF
terraform init -migrate-state
```

Then keep `bootstrap-account-access.tf`, `backend.tf` and `terraform.tfvars` in
your config repository, outside any directory climorc renders into.
