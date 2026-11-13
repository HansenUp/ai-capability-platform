"""Unwired compiler adaptation: intersect outer string bounds in nullable union.

Full validation stays unchanged. No output repair or semantic choice is made.
Only JSON-Schema positions are traversed; opaque const/enum values are data.
"""
from copy import deepcopy

POLICY = "native-nullable-string-bound-intersection-v1"


def adapt(schema):
    if not isinstance(schema, dict):
        return deepcopy(schema)
    result = deepcopy(schema)
    for key in ("$defs", "definitions", "properties", "patternProperties", "dependentSchemas"):
        if isinstance(result.get(key), dict):
            result[key] = {name: adapt(child) for name, child in result[key].items()}
    for key in ("oneOf", "anyOf", "allOf", "prefixItems"):
        if isinstance(result.get(key), list):
            result[key] = [adapt(child) for child in result[key]]
    for key in ("items", "additionalProperties", "contains", "propertyNames", "not", "if", "then", "else"):
        if isinstance(result.get(key), dict):
            result[key] = adapt(result[key])
    for union in ("anyOf", "oneOf"):
        if isinstance(result.get(union), list) and type(result.get("maxLength")) is int:
            for branch in result[union]:
                if isinstance(branch, dict) and branch.get("type") == "string":
                    existing = branch.get("maxLength")
                    if existing is None:
                        branch["maxLength"] = result["maxLength"]
                    elif type(existing) is int:
                        branch["maxLength"] = min(existing, result["maxLength"])
    return result
