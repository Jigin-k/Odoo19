
DOMAIN_HELP = (
    "Odoo domain as a JSON list of [field, operator, value] leaves, e.g. "
    "[[\"state\",\"=\",\"sale\"]]. Leaves are combined with AND by default - "
    "adding a second leaf NARROWS the result. For OR, put the \"|\" operator "
    "BEFORE the two leaves it joins (prefix notation): "
    "[\"|\", [\"name\",\"ilike\",\"desk\"], [\"description_sale\",\"ilike\",\"desk\"]]. "
    "Use \"ilike\" (case-insensitive substring) to look records up by name, "
    "not \"=\". When searching for a record by its name, prefer a SINGLE leaf "
    "on \"name\" - matching the same text against a second field as well will "
    "usually return nothing."
)

_ODOO_TYPE_TO_JSON = {
    "char": {"type": "string"},
    "text": {"type": "string"},
    "html": {"type": "string"},
    "boolean": {"type": "boolean"},
    "integer": {"type": "integer"},
    "float": {"type": "number"},
    "monetary": {"type": "number"},
    "date": {"type": "string", "format": "date"},
    "datetime": {"type": "string", "format": "date-time"},
    "binary": {"type": "string", "contentEncoding": "base64"},
    "many2one": {"type": "integer", "description": "Database id of the related record"},
    "selection": {"type": "string"},
    "many2many": {"type": "array", "items": {"type": "integer"}},
    "one2many": {"type": "array", "items": {"type": "integer"}},
    "json": {},
}


class SchemaError(Exception):

    def __init__(self, message, path=""):
        self.message = message
        self.path = path
        super().__init__(f"{path or '<root>'}: {message}")


def json_fragment_for_field(field_meta):
    ttype = field_meta.get("type", "char")
    fragment = dict(_ODOO_TYPE_TO_JSON.get(ttype, {"type": "string"}))
    if ttype == "selection" and field_meta.get("selection"):
        fragment["enum"] = [str(value) for value, _label in field_meta["selection"]]
    label = field_meta.get("string")
    if label and "description" not in fragment:
        fragment["description"] = label
    return fragment


def build_tool_schema(params):
    properties = {}
    required = []
    for spec in params or []:
        name = spec["name"]
        prop = {"type": spec.get("type", "string")}
        for carry in ("description", "enum", "items", "minimum", "maximum",
                      "minLength", "maxLength", "default", "format", "properties",
                      "required"):
            if carry in spec:
                if carry == "required" and not isinstance(spec[carry], list):
                    continue
                prop[carry] = spec[carry]
        if prop["type"] == "array" and "items" not in prop:
            prop["items"] = {}
        properties[name] = prop
        if spec.get("required"):
            required.append(name)
    schema = {
        "type": "object",
        "properties": properties,
        "additionalProperties": False,
    }
    if required:
        schema["required"] = required
    return schema


def validate(instance, schema, path=""):
    expected = schema.get("type")
    if expected and not _type_ok(instance, expected):
        raise SchemaError(f"expected {expected}", path)

    if "enum" in schema and instance not in schema["enum"]:
        raise SchemaError(f"must be one of {schema['enum']}", path)

    if isinstance(instance, dict):
        _validate_object(instance, schema, path)
    elif isinstance(instance, list):
        _validate_array(instance, schema, path)
    elif isinstance(instance, str):
        _validate_string(instance, schema, path)
    elif isinstance(instance, (int, float)) and not isinstance(instance, bool):
        _validate_number(instance, schema, path)
    return True


def _type_ok(instance, expected):
    checks = {
        "object": lambda v: isinstance(v, dict),
        "array": lambda v: isinstance(v, list),
        "string": lambda v: isinstance(v, str),
        "boolean": lambda v: isinstance(v, bool),
        "integer": lambda v: isinstance(v, int) and not isinstance(v, bool),
        "number": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool),
        "null": lambda v: v is None,
    }
    if isinstance(expected, list):
        return any(checks.get(t, lambda v: True)(instance) for t in expected)
    return checks.get(expected, lambda v: True)(instance)


def _validate_object(instance, schema, path):
    for name in schema.get("required", []):
        if name not in instance:
            raise SchemaError(f"missing required property '{name}'", path)
    properties = schema.get("properties", {})
    if schema.get("additionalProperties") is False:
        extra = set(instance) - set(properties)
        if extra:
            raise SchemaError(f"unexpected propert{'y' if len(extra) == 1 else 'ies'} "
                              f"{sorted(extra)}", path)
    for name, value in instance.items():
        if name in properties:
            validate(value, properties[name], f"{path}.{name}" if path else name)


def _validate_array(instance, schema, path):
    item_schema = schema.get("items")
    if not item_schema:
        return
    for index, value in enumerate(instance):
        validate(value, item_schema, f"{path}[{index}]")


def _validate_string(instance, schema, path):
    if "minLength" in schema and len(instance) < schema["minLength"]:
        raise SchemaError(f"shorter than minLength {schema['minLength']}", path)
    if "maxLength" in schema and len(instance) > schema["maxLength"]:
        raise SchemaError(f"longer than maxLength {schema['maxLength']}", path)


def _validate_number(instance, schema, path):
    if "minimum" in schema and instance < schema["minimum"]:
        raise SchemaError(f"below minimum {schema['minimum']}", path)
    if "maximum" in schema and instance > schema["maximum"]:
        raise SchemaError(f"above maximum {schema['maximum']}", path)
