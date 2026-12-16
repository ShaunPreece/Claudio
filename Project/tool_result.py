"""The result an in-process SDK tool returns, in the shape the SDK expects."""


def tool_result(body, is_error=False):
    """A text result. `is_error` tells Claude the call failed, so it does
    not read `body` as the tool's output."""
    out = {"content": [{"type": "text", "text": body}]}
    if is_error:
        out["is_error"] = True
    return out
