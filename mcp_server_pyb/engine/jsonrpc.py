import json

PARSE_ERROR = -32700
INVALID_REQUEST = -32600
METHOD_NOT_FOUND = -32601
INVALID_PARAMS = -32602
INTERNAL_ERROR = -32603
SERVER_UNAUTHENTICATED = -32001
SERVER_FORBIDDEN = -32002
SERVER_RATE_LIMITED = -32003
SERVER_APPROVAL_REQUIRED = -32010

_ERROR_MESSAGES = {
    PARSE_ERROR: "Parse error",
    INVALID_REQUEST: "Invalid Request",
    METHOD_NOT_FOUND: "Method not found",
    INVALID_PARAMS: "Invalid params",
    INTERNAL_ERROR: "Internal error",
    SERVER_UNAUTHENTICATED: "Unauthenticated",
    SERVER_FORBIDDEN: "Forbidden",
    SERVER_RATE_LIMITED: "Rate limited",
    SERVER_APPROVAL_REQUIRED: "Approval required",
}


class JsonRpcError(Exception):

    def __init__(self, code, message=None, data=None):
        self.code = code
        self.message = message or _ERROR_MESSAGES.get(code, "Error")
        self.data = data
        super().__init__(self.message)

    def to_dict(self):
        error = {"code": self.code, "message": self.message}
        if self.data is not None:
            error["data"] = self.data
        return error


class Request:

    __slots__ = ("method", "params", "id", "is_notification", "raw")

    def __init__(self, method, params, id_, is_notification, raw):
        self.method = method
        self.params = params
        self.id = id_
        self.is_notification = is_notification
        self.raw = raw


def parse(body):
    if isinstance(body, (bytes, bytearray)):
        body = body.decode("utf-8", errors="replace")
    if isinstance(body, str):
        try:
            payload = json.loads(body)
        except ValueError as error:
            raise JsonRpcError(PARSE_ERROR, data=str(error)) from error
    else:
        payload = body

    if isinstance(payload, list):
        if not payload:
            raise JsonRpcError(INVALID_REQUEST, data="Empty batch")
        return [_parse_one(entry) for entry in payload], True
    return [_parse_one(payload)], False


def _parse_one(entry):
    if not isinstance(entry, dict):
        return Request(None, {}, None, False, entry)
    method = entry.get("method")
    if not isinstance(method, str) or not method:
        return Request(None, entry.get("params") or {}, entry.get("id"), "id" not in entry, entry)
    params = entry.get("params", {})
    if not isinstance(params, (dict, list)):
        params = {}
    return Request(method, params, entry.get("id"), "id" not in entry, entry)


def result_response(request_id, result):
    return {"jsonrpc": "2.0", "id": request_id, "result": result}


def error_response(request_id, code, message=None, data=None):
    if isinstance(code, JsonRpcError):
        error = code.to_dict()
    else:
        error = {"code": code, "message": message or _ERROR_MESSAGES.get(code, "Error")}
        if data is not None:
            error["data"] = data
    return {"jsonrpc": "2.0", "id": request_id, "error": error}


def serialise(responses, is_batch):
    responses = [r for r in responses if r is not None]
    if not responses:
        return ""
    payload = responses if is_batch else responses[0]
    return json.dumps(payload, default=str, separators=(",", ":"))
