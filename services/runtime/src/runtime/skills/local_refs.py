"""Fail-closed local legacy Skill references; signed locks use their own loader."""
import re
from pathlib import Path

from ai_contract import SkillDir
from runtime.skills.verify import SKILL_VERIFY_FAILED, SkillVerifyError

_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}")


def load_local_refs(skill_refs, base: Path = Path("skills")) -> list[SkillDir]:
    """Validate every declared local directory before returning any Skill list.

    Version behavior is deliberately unchanged: omitted version remains "0";
    no frontmatter version matching or signature/authorization claim is added.
    """
    try:
        if type(skill_refs) is not list:
            raise ValueError("invalid references")
        if not skill_refs:
            return []
        root = Path(base).resolve(strict=True)
        if not root.is_dir():
            raise ValueError("invalid root")
        result = []
        for ref in skill_refs:
            if (type(ref) is not dict or type(ref.get("name")) is not str
                    or _NAME.fullmatch(ref["name"]) is None):
                raise ValueError("invalid name")
            directory = (root / ref["name"]).resolve(strict=True)
            if directory == root or not directory.is_relative_to(root) or not directory.is_dir():
                raise ValueError("invalid directory")
            source = (directory / "SKILL.md").resolve(strict=True)
            if not source.is_relative_to(root) or not source.is_file():
                raise ValueError("invalid source")
            with source.open("rb") as handle:
                handle.read(0)
            # Preserve the existing directory/value contract, including version
            # metadata. All local refs must pass before this list can escape.
            result.append(SkillDir(name=ref["name"], version=ref.get("version", "0"), path=Path(base) / ref["name"]))
        return result
    except (OSError, RuntimeError, ValueError, TypeError):
        raise SkillVerifyError(SKILL_VERIFY_FAILED, "Declared local Skill is invalid or unavailable") from None
