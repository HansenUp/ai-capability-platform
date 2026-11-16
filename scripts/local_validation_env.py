"""Explicit local model config loading; never shell-execute or print secrets."""
from __future__ import annotations

import os
from collections.abc import Mapping
from pathlib import Path
from urllib.parse import urlsplit

from dotenv import dotenv_values


def load_model_env(path: str | Path = ".env.local") -> tuple[str, ...]:
    values = dotenv_values(Path(path), interpolate=False)
    loaded = []
    for name, value in values.items():
        if not (name.startswith("RUNTIME_EXTERNAL_") or name == "EGRESS_ALLOWLIST"):
            continue
        if value is None:
            raise ValueError("Local model configuration contains an unset value")
        if name == "EGRESS_ALLOWLIST":
            value = ",".join(dict.fromkeys(v.strip() for v in
                (os.environ.get(name, "") + "," + value).split(",") if v.strip()))
            os.environ[name] = value
        else:
            os.environ.setdefault(name, value)
        loaded.append(name)
    if not loaded:
        raise ValueError("Local model configuration not found")
    return tuple(loaded)


def fixture_egress(environ: Mapping[str, str]) -> str:
    """Keep default fixture closed; preserve explicit model origins only on opt-in.

    Endpoints never grant their own egress permission. Fail before starting a
    fixture if an explicitly enabled provider lacks its independent allowlist.
    """
    defaults = ["http://idp.test"]
    # 显式回环放行口（R2_EGRESS_EXTRA）：本机合成验收需要 Console → 自建能力网关时使用。
    # 只接受回环 origin（127.0.0.1 / localhost / ::1），非回环项一律忽略——不扩大出站面，
    # 也不改变默认夹具"除 idp.test 外全关"的语义。
    for item in (environ.get("R2_EGRESS_EXTRA") or "").split(","):
        item = item.strip().rstrip("/")
        if not item:
            continue
        try:
            parsed = urlsplit(item)
        except ValueError:
            continue
        if parsed.scheme in {"http", "https"} and parsed.hostname in {"127.0.0.1", "localhost", "::1"}:
            defaults.append(item)
    if not (environ.get("RUNTIME_EXTERNAL_VALIDATION_ENABLED") == "1"
            and environ.get("RUNTIME_EXTERNAL_SEMANTIC_VALIDATION") == "1"):
        return ",".join(defaults)

    def origin(value):
        parsed = urlsplit(value)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username or parsed.password:
            raise ValueError("Invalid explicit validation origin")
        return parsed.scheme, parsed.hostname, parsed.port or (443 if parsed.scheme == "https" else 80)

    configured = [x.strip() for x in environ.get("EGRESS_ALLOWLIST", "").split(",") if x.strip()]
    allowed = {origin(value) for value in configured}
    for kind in ("CHAT", "EMBEDDING", "RERANK"):
        endpoint = environ.get(f"RUNTIME_EXTERNAL_{kind}_BASE_URL", "")
        if origin(endpoint) not in allowed:
            raise ValueError("Explicit model endpoint missing from validation allowlist")
    return ",".join(dict.fromkeys([*defaults, *configured]))
