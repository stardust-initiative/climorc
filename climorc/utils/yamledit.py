"""Edit a YAML config file in place, keeping its comments and key order.

The CLI writes clusters.yaml and bucket-sync.yaml for the operator (`clusters add`,
`clusters remove`, `bucket-sync job add`, ...). A plain load-and-dump would drop every
comment in a file people also edit by hand, so edits round-trip through ruamel.yaml.
"""

from collections.abc import Callable
from contextlib import contextmanager
from pathlib import Path

from ruamel.yaml import YAML
from ruamel.yaml.comments import CommentedMap


def _yaml() -> YAML:
    y = YAML()
    y.preserve_quotes = True
    y.width = 10_000
    y.indent(mapping=2, sequence=4, offset=2)
    return y


@contextmanager
def edit(path: Path):
    """Yield the file's document as a mapping; write it back if the block succeeds."""
    y = _yaml()
    doc = y.load(path.read_text()) if path.is_file() else None
    if doc is None:
        doc = CommentedMap()
    yield doc
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w") as fh:
        y.dump(doc, fh)


def section(doc, key: str) -> CommentedMap:
    """``doc[key]`` as a mapping, created (or replaced, if it was empty) when needed."""
    if not isinstance(doc.get(key), dict):
        doc[key] = CommentedMap()
    return doc[key]


def update(path: Path, change: Callable[[CommentedMap], None]) -> None:
    """Apply ``change`` to the document at ``path`` and write it back."""
    with edit(path) as doc:
        change(doc)
