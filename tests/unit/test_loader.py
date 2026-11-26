import pytest

from taskforge.loader import ChallengeLoadError, discover_challenges, load_challenge


def test_loads_scaffolded_challenge(scaffolded):
    ch = load_challenge(scaffolded)
    assert ch.spec.id == "sample-challenge"
    assert ch.starter_dir == scaffolded.resolve() / "starter"


def test_directory_must_match_id(scaffolded, tmp_path):
    renamed = scaffolded.rename(tmp_path / "other-name")
    with pytest.raises(ChallengeLoadError, match="must match challenge id"):
        load_challenge(renamed)


def test_missing_definition(tmp_path):
    with pytest.raises(ChallengeLoadError, match="not found"):
        load_challenge(tmp_path)


def test_unsafe_yaml_tags_are_rejected(tmp_path):
    d = tmp_path / "x"
    d.mkdir()
    (d / "challenge.yaml").write_text("!!python/object/apply:os.system ['echo pwned']\n")
    with pytest.raises(ChallengeLoadError, match="invalid YAML"):
        load_challenge(d)


def test_non_mapping_rejected(tmp_path):
    d = tmp_path / "x"
    d.mkdir()
    (d / "challenge.yaml").write_text("- a\n- b\n")
    with pytest.raises(ChallengeLoadError, match="mapping"):
        load_challenge(d)


def test_schema_errors_are_readable(scaffolded):
    text = (scaffolded / "challenge.yaml").read_text().replace("difficulty: beginner", "difficulty: easy")
    (scaffolded / "challenge.yaml").write_text(text)
    with pytest.raises(ChallengeLoadError) as info:
        load_challenge(scaffolded)
    assert any(p.startswith("difficulty:") for p in info.value.problems)


def test_discover(scaffolded):
    assert discover_challenges(scaffolded.parent) == [scaffolded]
