
MISSING = object()


def diff_record(before, after, only_fields=None):
    fields = list(only_fields) if only_fields else sorted(set(before) | set(after))
    changes = []
    for name in fields:
        old = before.get(name, MISSING)
        new = after.get(name, MISSING)
        if _normalise(old) != _normalise(new):
            changes.append({
                "field": name,
                "before": None if old is MISSING else old,
                "after": None if new is MISSING else new,
            })
    return changes


def diff_recordset(before_by_id, after_by_id, model, only_fields=None):
    lines = []
    all_ids = sorted(set(before_by_id) | set(after_by_id))
    for res_id in all_ids:
        before = before_by_id.get(res_id)
        after = after_by_id.get(res_id)
        if before is None:
            for name, value in sorted((after or {}).items()):
                lines.append(_line(model, res_id, "create", name, MISSING, value))
        elif after is None:
            for name, value in sorted(before.items()):
                lines.append(_line(model, res_id, "unlink", name, value, MISSING))
        else:
            for change in diff_record(before, after, only_fields):
                lines.append(_line(model, res_id, "write", change["field"],
                                   change["before"], change["after"]))
    return lines


def summarise(lines):
    creates = {}
    writes = {}
    unlinks = {}
    for line in lines:
        bucket = {"create": creates, "write": writes, "unlink": unlinks}[line["op"]]
        bucket.setdefault(line["res_model"], set())
        if line["op"] == "write":
            bucket[line["res_model"]].add((line["res_id"], line["field"]))
        else:
            bucket[line["res_model"]].add(line["res_id"])
    parts = []
    for model, keys in sorted(writes.items()):
        parts.append(f"{len(keys)} field{'s' if len(keys) != 1 else ''} on "
                     f"{len({k[0] for k in keys})} {model}")
    for model, ids in sorted(creates.items()):
        parts.append(f"{len(ids)} new {model}")
    for model, ids in sorted(unlinks.items()):
        parts.append(f"{len(ids)} deleted {model}")
    return ", ".join(parts) or "no change"


def invert(lines):
    inverse = []
    for line in lines:
        if line["op"] == "write":
            inverse.append(dict(line, op="write",
                                before=line["after"], after=line["before"],
                                display_before=line.get("display_after"),
                                display_after=line.get("display_before")))
        elif line["op"] == "create":
            inverse.append(dict(line, op="unlink"))
        elif line["op"] == "unlink":
            inverse.append(dict(line, op="create"))
    return inverse


def _normalise(value):
    if value is MISSING:
        return MISSING
    if value in (False, None, ""):
        return None
    if isinstance(value, (list, tuple)):
        return tuple(_normalise(item) for item in value)
    return value


def _line(model, res_id, op, field, before, after):
    return {
        "res_model": model,
        "res_id": res_id,
        "op": op,
        "field": field,
        "before": None if before is MISSING else before,
        "after": None if after is MISSING else after,
    }
