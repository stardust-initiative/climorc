<!--
Thanks for contributing to climorc! Keep PRs focused. See CONTRIBUTING.md for
dev setup and the checks your change must pass.
-->

## What & why

<!-- What does this change do, and why? Link any related issue (e.g. Fixes #123). -->

## Scope

- **Cloud:** <!-- AWS / GCP / both / cloud-agnostic -->
- **Layer:** <!-- climorc CLI / Terraform / Ansible / bakery / observability / docs / CI -->

## How tested

<!--
How did you verify this? e.g. `uv run pytest`, `terraform validate`, bats,
molecule, a real cluster op. Behavior-changing infra/cluster changes should say
what was exercised.
-->

## Checklist

- [ ] Tests / validation pass locally (`uv run pytest`, and `terraform validate` / bats / molecule if relevant)
- [ ] No account-specific values committed (project IDs, account numbers, ARNs, emails, real bucket names) — org naming uses `PREFIX`, account identifiers stay in gitignored `.env` / `*.tfvars`
- [ ] Docs updated if behavior or configuration changed
