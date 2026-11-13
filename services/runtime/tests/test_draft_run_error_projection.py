"""Only fixed persisted error codes can enter the owned debug receipt."""
import pytest
from runtime.draft_execution import safe_run_error_code

@pytest.mark.parametrize("payload,expected", [
    ({"code": "RAG_GENERATION_CITATION_INVALID", "message": "private raw output"}, "RAG_GENERATION_CITATION_INVALID"),
    ({"code": "RAG_GENERATION_OUTPUT_INVALID"}, "RAG_GENERATION_OUTPUT_INVALID"),
    ({"code": "provider secret text"}, None),
    ({"code": ["RAG_GENERATION_FAILED"]}, None),
    ({"message": "RAG_GENERATION_CITATION_INVALID"}, None),
    (None, None),
])
def test_only_fixed_codes(payload, expected):
    assert safe_run_error_code(payload) == expected
