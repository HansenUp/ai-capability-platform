"""Actual Console HTTP/ORM preserves explicit empty versus legacy omission."""
from copy import deepcopy
from uuid import uuid4

import pytest


@pytest.mark.parametrize("config", [{"tools": []}, {}, {"tools": ["echo"]}])
def test_saved_config_and_metadata_edit_do_not_reinterpret_tool_selection(c, config):
    headers = {"X-Console-User": "owner", "X-Console-Role": "ADMIN", "X-Console-Tenant": uuid4().hex}
    config = {**config, "opaque": {"title": None, "default": [False, 0, 1.0]}}
    body = {"agent_id": "tool-save", "version": "1", "system_prompt": "Public text",
            "model_alias": "default-chat", "harness": "mock", "config": config, "expected_revision": 0}
    first = c.post("/agents", headers=headers, json=body)
    assert first.status_code == 201, first.text
    assert first.json()["config"] == config
    updated = deepcopy(config)
    updated["presentation"] = {"name": "Changed metadata"}
    response = c.post("/agents", headers=headers, json=body | {"expected_revision": 1, "config": updated})
    assert response.status_code == 201 and response.json()["config"] == updated
    stored = c.get("/agents", headers=headers).json()[0]
    assert stored["config"] == updated
    assert ("tools" in stored["config"]) == ("tools" in config)
    rejected = c.post("/agents", headers=headers | {"X-Console-User": "other"},
                      json=body | {"expected_revision": 2, "config": {"tools": []}})
    assert rejected.status_code == 403
    assert c.get("/agents", headers=headers).json()[0]["config"] == updated
