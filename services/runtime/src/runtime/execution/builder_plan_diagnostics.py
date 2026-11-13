"""Safe structural failure classification, never exception messages/inputs/locals."""
import json
import re

from pydantic import ValidationError

_SAFE = re.compile(r"[A-Za-z_][A-Za-z0-9_.]{0,127}")


def describe_failure(exc: Exception, *, stage: str) -> dict:
    if isinstance(exc, ValidationError):
        kind, reason = "validation_error", "SCHEMA_VALIDATION_REJECTED"
    elif isinstance(exc, json.JSONDecodeError):
        kind, reason = "json_decode_error", "NATIVE_JSON_INVALID"
    elif isinstance(exc, ValueError):
        kind, reason = "value_error", "CONTRACT_REJECTED"
    else:
        kind, reason = "other", "UNCLASSIFIED_FAILURE"
    result = {"reason_code": reason, "exception_kind": kind, "sites": [], "validation_errors": []}
    trace = exc.__traceback__
    while trace is not None:
        module = trace.tb_frame.f_globals.get("__name__", "")
        function = trace.tb_frame.f_code.co_name
        if (type(module) is str and module.startswith("runtime.execution.")
                and _SAFE.fullmatch(module) and _SAFE.fullmatch(function)):
            result["sites"].append({"module":module,"function":function,"line":trace.tb_lineno})
        trace = trace.tb_next
    result["sites"] = result["sites"][-10:]
    if isinstance(exc, ValidationError):
        for error in exc.errors(include_input=False, include_context=False, include_url=False)[:10]:
            # Pydantic's message can interpolate user values. Keep only its fixed
            # structural type and sanitized location, never msg/input/context.
            location = [v if type(v) is int else v if type(v) is str and _SAFE.fullmatch(v)
                        else "<key>" for v in error.get("loc", ())[:12]]
            error_type = error.get("type", "unknown")
            if not isinstance(error_type, str) or _SAFE.fullmatch(error_type) is None:
                error_type = "unknown"
            result["validation_errors"].append({"type":error_type,"location":location})
    return result
