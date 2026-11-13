from pathlib import Path

import pytest

from runtime.skills.local_refs import load_local_refs
from runtime.skills.verify import SKILL_VERIFY_FAILED, SkillVerifyError


def skill(root, name="valid"):
    path = root / name
    path.mkdir(parents=True)
    (path / "SKILL.md").write_text("# Valid local Skill")
    return path


def test_existing_repository_skill_preserves_path_and_version():
    refs = [{"name":"ticket-summary"},{"name":"ticket-summary","version":"legacy-label"}]
    result = load_local_refs(refs)
    assert [s.version for s in result] == ["0","legacy-label"]
    assert all(s.path == Path("skills/ticket-summary") for s in result)
    assert refs == [{"name":"ticket-summary"},{"name":"ticket-summary","version":"legacy-label"}]


def test_valid_custom_root_all_or_nothing_and_empty_missing_root(tmp_path):
    path = skill(tmp_path)
    assert load_local_refs([{"name":"valid","version":"2"}],tmp_path)[0].path == path
    assert load_local_refs([],tmp_path / "missing") == []
    with pytest.raises(SkillVerifyError) as exc:
        load_local_refs([{"name":"valid"},{"name":"missing"}],tmp_path)
    assert exc.value.code == SKILL_VERIFY_FAILED
    assert str(tmp_path) not in str(exc.value)


@pytest.mark.parametrize("name", ["", ".", "..", "../outside", "/absolute", "a/b", "a\\b", "a"*65, "x\x00"])
def test_illegal_names_rejected(tmp_path, name):
    with pytest.raises(SkillVerifyError) as exc:
        load_local_refs([{"name":name}],tmp_path)
    assert exc.value.code == SKILL_VERIFY_FAILED


@pytest.mark.parametrize("refs", [None, {}, "valid", [None], [{}], [{"name":False}]])
def test_invalid_reference_shapes_are_fixed_failures(tmp_path, refs):
    with pytest.raises(SkillVerifyError):
        load_local_refs(refs,tmp_path)


def test_missing_source_and_directory_source_fail(tmp_path):
    path = tmp_path / "valid"
    path.mkdir()
    with pytest.raises(SkillVerifyError):
        load_local_refs([{"name":"valid"}],tmp_path)
    (path / "SKILL.md").mkdir()
    with pytest.raises(SkillVerifyError):
        load_local_refs([{"name":"valid"}],tmp_path)


def test_symlink_escape_skill_or_source_rejected(tmp_path):
    root = tmp_path / "skills"
    root.mkdir()
    outside = skill(tmp_path / "outside")
    (root / "escape").symlink_to(outside, target_is_directory=True)
    with pytest.raises(SkillVerifyError):
        load_local_refs([{"name":"escape"}],root)
    normal = root / "normal"
    normal.mkdir()
    (normal / "SKILL.md").symlink_to(outside / "SKILL.md")
    with pytest.raises(SkillVerifyError):
        load_local_refs([{"name":"normal"}],root)


def test_inside_root_symlink_and_legacy_version_still_valid(tmp_path):
    path = skill(tmp_path)
    (tmp_path / "alias").symlink_to(path, target_is_directory=True)
    result = load_local_refs([{"name":"alias","version":"not-frontmatter-version"}],tmp_path)
    assert result[0].path == tmp_path / "alias"
    assert result[0].version == "not-frontmatter-version"


def test_unreadable_source_open_is_fixed_verification_failure(tmp_path, monkeypatch):
    path = skill(tmp_path)
    original = Path.open
    def blocked(self, *args, **kwargs):
        if self == path / "SKILL.md":
            raise PermissionError("private machine path must not escape")
        return original(self, *args, **kwargs)
    monkeypatch.setattr(Path, "open", blocked)
    with pytest.raises(SkillVerifyError) as exc:
        load_local_refs([{"name":"valid"}],tmp_path)
    assert exc.value.code == SKILL_VERIFY_FAILED
    assert "private machine" not in str(exc.value)
