"""Shared, side-effect-free helpers for the cluster lifecycle sub-apps.

Pure path/alias logic used by both ``climorc aws cluster`` and
``climorc gcp cluster``. The subprocess calls themselves live in the per-cloud
modules (so their tests patch ``climorc.{aws,gcp}.cluster.run`` directly).
"""

import re
from pathlib import Path

import climorc.config
from climorc.utils.paths import org_cesm_templates_dir, own_tool, project_root, tool_root
from climorc.workspace import render_deployment, render_inventory


def backend_type(dep: Path) -> str | None:
    """The backend a deployment root declares (``s3``/``gcs``), read from backend.tf.

    Only the AWS (``s3``) backend takes a credential profile, so the init argv must
    know which one it is building for.
    """
    backend_tf = dep / "backend.tf"
    if not backend_tf.is_file():
        return None
    match = re.search(r'backend\s+"(\w+)"', backend_tf.read_text())
    return match.group(1) if match else None


def terraform_init_cmd(dep: Path) -> list[str]:
    """The ``terraform init`` argv for a deployment root, including its backend config.

    Terraform backend blocks cannot interpolate variables, so every root here uses a
    *partial* backend: the tracked ``backend.tf`` holds deployment identity (state
    key/prefix, region) and the org-specific bucket is supplied at init time.

    That bucket is fully derivable from settings — ``{prefix}-tfstate`` unless
    ``CLIMORC_TF_STATE_BUCKET`` overrides — so it is passed as
    ``-backend-config=key=value`` and there is no per-root file to create. A root
    that needs to diverge (a different bucket, extra backend keys) can still drop a
    ``backend.hcl`` beside its ``backend.tf``; when present it wins outright, which
    is also why an existing checkout keeps working unchanged.

    The ``-backend-config`` file path is absolute, so it does not depend on how
    Terraform resolves relative paths under ``-chdir``.

    ``-upgrade`` because ``.terraform.lock.hcl`` is gitignored: a workspace's lock pins
    only whatever its machine resolved first, so it reproduces nothing across
    operators. Without it, a provider major bump (#227, google 7 -> 8) turns every
    already-initialised workspace into "locked provider ... does not match configured
    version constraint" until someone hand-runs ``init -upgrade``; with it, an old
    workspace resolves exactly as a fresh one does.
    """
    cmd = ["terraform", f"-chdir={dep}", "init", "-input=false", "-upgrade"]

    # A root rendered from a per-cluster template names its own state prefix here
    # (climorc.roots). It goes first, so an operator's backend.hcl can still override it.
    generated = dep / "climorc.backend.hcl"
    if generated.is_file():
        cmd.append(f"-backend-config={generated}")

    override = dep / "backend.hcl"
    if override.is_file():
        return cmd + [f"-backend-config={override}"]

    # Reference the singleton via the module (not a captured binding) so a test
    # that reloads climorc.config still sees the current settings instance.
    settings = climorc.config.settings
    cmd.append(f"-backend-config=bucket={settings.terraform.state_bucket}")
    if backend_type(dep) == "s3":
        # backend.tf names the cluster's own region, but the one state bucket lives in
        # one region, and S3 answers any other with a 301 that Terraform does not
        # follow: a cluster outside the bucket's region could not even init.
        state_region = settings.terraform.state_region or settings.aws.default_region
        if state_region:
            cmd.append(f"-backend-config=region={state_region}")
        if settings.aws.default_profile:
            # Empty profile = default credential chain; passing profile="" would
            # instead make Terraform look for a profile literally named "".
            cmd.append(f"-backend-config=profile={settings.aws.default_profile}")
    return cmd


def is_prod(alias: str) -> bool:
    """Whether a cluster alias is a production cluster.

    Prod aliases carry no suffix (``<alias>``); dev clusters end
    in ``-dev``. Used to gate destructive prod operations (AGENTS.md: prod
    teardown requires human confirmation).
    """
    return not alias.endswith("-dev")


def deployment_dir(cfg: dict) -> Path:
    """Absolute path to a cluster's Terraform deployment directory.

    A minimal registry entry has no directory to point at, so the root is rendered
    into the workspace on demand — that is what lets a config repo hold one YAML file
    and no Terraform. An entry that *does* name a ``deployment_dir`` keeps its
    hand-maintained root, resolved against the config root rather than the tool.
    """
    if "deployment_dir" in cfg:
        return project_root() / cfg["deployment_dir"]
    return render_deployment(cfg, prefix=climorc.config.settings.aws.prefix)


def ansible_dir(cloud: str) -> Path:
    """Absolute path to a cloud's Ansible root (holds ``playbooks/site.yml``).

    The playbooks ship with climorc, so this resolves against the tool root.
    """
    return tool_root() / cloud / "ansible"


def ansible_inventory(cfg: dict) -> Path:
    """Absolute path to a cluster's Ansible inventory file.

    Rendered from the registry entry unless the entry names one, in which case that
    file (and its adjacent ``group_vars``) is used as-is.
    """
    if "ansible_inventory" in cfg:
        return project_root() / cfg["ansible_inventory"]
    return render_inventory(cfg)


def ansible_playbook_cmd(inventory: Path, hosts: str | None = None) -> list[str]:
    """The ``ansible-playbook`` argv for a cluster's site playbook.

    Run with ``cwd=ansible_dir(cloud)`` so ``playbooks/site.yml`` and the ansible
    config resolve; the inventory is passed absolute so its adjacent group_vars
    are found regardless of cwd.

    ``hosts`` is the group the playbook targets. Passing it as ``--limit`` makes an
    inventory that yields no such host an error: without it Ansible prints "skipping:
    no hosts matched" and exits 0, so a deploy whose inventory plugin could not load
    reported success having configured nothing.
    """
    argv = [own_tool("ansible-playbook"), "-i", str(inventory), "playbooks/site.yml"]
    if hosts:
        argv += ["--limit", hosts]
    # An org's CIME templates, when it ships any, reach the role as an extra-var rather
    # than a committed group_var: the path is absolute and machine-specific, so writing
    # it into a rendered inventory would make that inventory unportable and break the
    # render snapshot. Absent, the role uses climorc's own templates.
    org_templates = org_cesm_templates_dir()
    if org_templates:
        argv += ["-e", f"cime_templates_dir={org_templates}"]
    return argv
