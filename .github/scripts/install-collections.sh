#!/usr/bin/env bash
# Install the Ansible collections CI needs. Galaxy first; if Galaxy is down,
# the same collections from the `ansible` package on PyPI, which bundles them
# (ansible 11 pairs with ansible-core 2.18). Either way, every collection must
# satisfy its range in requirements.yml.
set -euo pipefail
req=shared/ansible/collections/requirements.yml
dest=shared/ansible/collections
# Look only in dest, so collections elsewhere (~/.ansible) never count as installed.
export ANSIBLE_COLLECTIONS_PATH="$dest"

if ! uv run ansible-galaxy collection install -r "$req" -p "$dest"; then
  echo "::warning::Ansible Galaxy unavailable; installing collections from the ansible package on PyPI"
  tmp=$(mktemp -d)
  uvx pip download "ansible>=11,<12" --no-deps -d "$tmp" -q
  uv run python -I - "$tmp"/ansible-*.whl "$dest" "$req" <<'PY'
import sys, zipfile, yaml
whl, dest, req = sys.argv[1:]
z = zipfile.ZipFile(whl)
for c in yaml.safe_load(open(req))["collections"]:
    prefix = "ansible_collections/" + c["name"].replace(".", "/") + "/"
    members = [m for m in z.namelist() if m.startswith(prefix)]
    if not members:
        sys.exit(f"{c['name']} is not in {whl}")
    z.extractall(dest, members)
PY
fi

uv run python -I - "$dest" "$req" <<'PY'
import sys, json, yaml, pathlib
from packaging.specifiers import SpecifierSet
dest, req = sys.argv[1:]
bad = 0
for c in yaml.safe_load(open(req))["collections"]:
    manifest = pathlib.Path(dest, "ansible_collections", *c["name"].split("."), "MANIFEST.json")
    version = json.loads(manifest.read_text())["collection_info"]["version"]
    ok = version in SpecifierSet(c["version"])
    bad += not ok
    print(f"{'ok ' if ok else 'BAD'} {c['name']} {version} ({c['version']})")
sys.exit(bad)
PY
