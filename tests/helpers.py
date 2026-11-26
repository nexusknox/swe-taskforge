"""Shared helpers for the toolkit's own tests."""

from __future__ import annotations

from pathlib import Path

import yaml


def edit_spec(challenge_dir: Path, mutate) -> None:
    """Load challenge.yaml as a dict, let ``mutate`` change it, write it back."""
    spec_path = challenge_dir / "challenge.yaml"
    data = yaml.safe_load(spec_path.read_text())
    mutate(data)
    spec_path.write_text(yaml.safe_dump(data, sort_keys=False))
