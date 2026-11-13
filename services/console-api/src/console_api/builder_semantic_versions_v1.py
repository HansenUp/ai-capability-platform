"""Fixed semantic extraction registry; stored sources never follow new defaults."""

V3 = "builder-semantic-extract-v3"
V4 = "builder-semantic-extract-v4"
V5 = "builder-semantic-extract-v5"
V6 = "builder-semantic-extract-v6"
V7 = "builder-semantic-extract-v7"
V8 = "builder-semantic-extract-v8"
V9 = "builder-semantic-extract-v9"
NEW_PROTOCOL = V4


def get(protocol):
    if protocol == V3:
        from ai_contract import builder_semantic_extract_v3

        return builder_semantic_extract_v3
    if protocol == V4:
        from ai_contract import builder_semantic_extract_v4

        return builder_semantic_extract_v4
    if protocol == V5:
        from ai_contract import builder_semantic_extract_v5

        return builder_semantic_extract_v5
    if protocol == V6:
        from ai_contract import builder_semantic_extract_v6

        return builder_semantic_extract_v6
    if protocol == V7:
        from ai_contract import builder_semantic_extract_v7

        return builder_semantic_extract_v7
    if protocol == V8:
        from ai_contract import builder_semantic_extract_v8

        return builder_semantic_extract_v8
    if protocol == V9:
        from ai_contract import builder_semantic_extract_v9

        return builder_semantic_extract_v9
    raise ValueError("Unsupported explicit semantic extraction version")


def of_turn(value):
    # Before this registry existed only v3 could create semantic service turns.
    protocol = value.get("semantic_extract_protocol", V3)
    selected = get(protocol)
    if "semantic_extract_contract_digest" in value and value["semantic_extract_contract_digest"] != selected.contract_digest():
        raise ValueError("Original semantic contract changed")
    if protocol in {V4, V5, V6, V7, V8, V9} and "semantic_extract_contract_digest" not in value:
        raise ValueError("New semantic version requires original contract digest")
    return selected
