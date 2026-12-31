"""Map supported native question schemas to explicit user choices."""


async def form(trace, data):
    schema = data.get("requestedSchema") or data.get("schema") or {}
    fields = []
    for key, spec in schema.get("properties", {}).items():
        if spec.get("type") not in ("string", "array"):
            return None
        multiple = spec["type"] == "array"
        values = (spec.get("items") if multiple else spec) or {}
        choices = [
            {"id": v, "label": v} for v in values.get("enum", []) if isinstance(v, str)
        ]
        if multiple and not choices:
            return None
        fields.append(
            {
                "id": key,
                "label": spec.get("title") or key,
                "required": key in schema.get("required", []),
                "kind": "multiple" if multiple else "single" if choices else "text",
                "choices": choices,
            }
        )
    if fields:
        return await trace.ask(data.get("message") or "请补充信息", [], fields=fields)
