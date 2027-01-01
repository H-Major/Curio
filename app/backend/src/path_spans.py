"""Display-only Unicode ranges. Never infer a file grant from a question."""

from pydantic import TypeAdapter

from contracts import PathSpan, validate_spans
from db import Fault

_adapter = TypeAdapter(list[PathSpan])


def encode(text, spans):
    try:
        parsed = _adapter.validate_python(spans)
        validate_spans(text, parsed)
    except ValueError:
        raise Fault("VALIDATION_ERROR", 422) from None
    return _adapter.dump_json(parsed).decode()


def fields(row):
    if not row or (raw := row.get("path_spans")) in (None, "[]"):
        return {}
    try:
        spans = _adapter.validate_json(raw)
        validate_spans(row.get("body", row.get("question", "")), spans)
    except ValueError:
        return {}
    return {"path_spans": _adapter.dump_python(spans)} if spans else {}
