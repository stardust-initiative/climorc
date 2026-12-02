# Security Policy

## Supported Versions

`climorc` is released from `main`. Security fixes are applied to `main`; there
are no separately maintained release branches.

## Reporting a Vulnerability

**Please do not report security vulnerabilities through public GitHub issues,
pull requests, or discussions.**

Report vulnerabilities privately through GitHub's **Private Vulnerability
Reporting**:

1. Go to the repository's **Security** tab.
2. Click **Report a vulnerability**.
3. Fill in the advisory form with as much detail as you can.

This opens a private channel visible only to you and the maintainers. If you are
unable to use Private Vulnerability Reporting, contact a maintainer directly and
ask for a secure channel — do not disclose details publicly first.

### What to include

- A description of the issue and the impact you believe it has.
- Steps to reproduce (a proof of concept, affected commands, or config).
- Any known workarounds.

### What to expect

- We aim to acknowledge a report within a few business days.
- We will confirm the issue, determine its severity, and keep you updated on
  remediation progress.
- Once a fix is available, we will coordinate disclosure with you and credit you
  in the advisory unless you prefer to remain anonymous.

## Scope notes

`climorc` orchestrates cloud infrastructure. It **does not store long-lived
secrets in the repository** — cloud credentials are resolved at runtime from the
provider credential chain (AWS profiles / GCP ADC) and from cloud secret managers
(AWS Secrets Manager, GCP Secret Manager). Deployment-specific identifiers
(account IDs, project IDs, bucket names) are provided via gitignored local files
(`.env`, Terraform `*.tfvars`, `backend.hcl`) — never commit them. See
[docs/CONFIGURATION.md](docs/CONFIGURATION.md).

Reports about **your own** misconfigured deployment (e.g. an over-permissive IAM
policy you applied) are best handled in your cloud account, not here — but if you
believe a **default** in this repository is insecure, we want to hear about it.
