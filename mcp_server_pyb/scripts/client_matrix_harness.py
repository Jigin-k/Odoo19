#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import queue
import ssl
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

REVISION_STATELESS = "2026-07-28"
REVISION_SESSIONED = "2025-11-25"
REVISION_LEGACY_SSE = "2025-06-18"
ALL_REVISIONS = (REVISION_STATELESS, REVISION_SESSIONED, REVISION_LEGACY_SSE)

PARITY_READ_TOOLS = (
    "search_records", "read_records", "search_count", "read_group", "get_messages",
)

PASS, FAIL, SKIP, MANUAL = "PASS", "FAIL", "SKIP", "MANUAL"


class Result:

    def __init__(self, step: str, status: str, detail: str = "", data=None):
        self.step = step
        self.status = status
        self.detail = detail
        self.data = data

    def as_dict(self):
        return {"step": self.step, "status": self.status, "detail": self.detail}

    def __str__(self):
        mark = {PASS: "ok  ", FAIL: "FAIL", SKIP: "skip", MANUAL: "man "}[self.status]
        line = "  [%s] %s" % (mark, self.step)
        return line + ("\n         %s" % self.detail if self.detail else "")


class TransportError(RuntimeError):
    pass


class HttpTransport:

    name = "Streamable HTTP"

    def __init__(self, base_url, token, revision, timeout=30, insecure=False):
        self.url = base_url.rstrip("/") + "/mcp"
        self.token = token
        self.revision = revision
        self.timeout = timeout
        self._id = 0
        self._ctx = ssl._create_unverified_context() if insecure else None
        self.last_response_headers = {}

    def open(self):
        return self

    def close(self):
        pass

    def call(self, method, params=None):
        self._id += 1
        payload = {"jsonrpc": "2.0", "id": self._id, "method": method}
        if params is not None:
            payload["params"] = params
        body = json.dumps(payload).encode()
        req = urllib.request.Request(self.url, data=body, method="POST")
        req.add_header("Content-Type", "application/json")
        req.add_header("Accept", "application/json, text/event-stream")
        req.add_header("Authorization", "Bearer %s" % self.token)
        req.add_header("MCP-Protocol-Version", self.revision)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout, context=self._ctx) as resp:
                self.last_response_headers = dict(resp.headers.items())
                raw = resp.read().decode()
        except urllib.error.HTTPError as error:
            raw = error.read().decode()
            self.last_response_headers = dict(error.headers.items())
            if not raw:
                raise TransportError("HTTP %s from %s" % (error.code, self.url)) from error
        except urllib.error.URLError as error:
            raise TransportError("cannot reach %s (%s)" % (self.url, error.reason)) from error
        try:
            return json.loads(raw)
        except ValueError as error:
            raise TransportError("non-JSON response: %s" % raw[:200]) from error


class SseTransport:

    name = "HTTP+SSE (legacy)"

    def __init__(self, base_url, token, revision, timeout=30, insecure=False):
        self.base = base_url.rstrip("/")
        self.token = token
        self.revision = revision
        self.timeout = timeout
        self._ctx = ssl._create_unverified_context() if insecure else None
        self._id = 0
        self._messages = queue.Queue()
        self._endpoint = None
        self._stream = None
        self._thread = None
        self._stop = threading.Event()
        self._pump_error = None
        self._pump_done = threading.Event()
        self.last_response_headers = {}

    def open(self):
        req = urllib.request.Request(self.base + "/mcp/sse", method="GET")
        req.add_header("Accept", "text/event-stream")
        req.add_header("Authorization", "Bearer %s" % self.token)
        req.add_header("MCP-Protocol-Version", self.revision)
        try:
            self._stream = urllib.request.urlopen(req, timeout=self.timeout, context=self._ctx)
        except urllib.error.HTTPError as error:
            raise TransportError("SSE handshake HTTP %s: %s"
                                 % (error.code, error.read().decode()[:200])) from error
        except urllib.error.URLError as error:
            raise TransportError("cannot reach %s/mcp/sse (%s)"
                                 % (self.base, error.reason)) from error

        endpoint_seen = threading.Event()

        def pump():
            event, data = None, []
            try:
                for raw in self._stream:
                    if self._stop.is_set():
                        break
                    line = raw.decode(errors="replace").rstrip("\r\n")
                    if line.startswith(":"):
                        continue
                    if line.startswith("event:"):
                        event = line[6:].strip()
                    elif line.startswith("data:"):
                        data.append(line[5:].strip())
                    elif line == "":
                        payload = "\n".join(data)
                        if event == "endpoint" and payload:
                            self._endpoint = payload
                            endpoint_seen.set()
                        elif event == "message" and payload:
                            self._messages.put(payload)
                        event, data = None, []
            except Exception as error:
                if not self._stop.is_set():
                    self._pump_error = error
            finally:
                self._pump_done.set()
                endpoint_seen.set()

        self._thread = threading.Thread(target=pump, daemon=True)
        self._thread.start()
        endpoint_seen.wait(self.timeout)
        if self._pump_error is not None:
            raise TransportError("SSE stream failed: %s" % self._pump_error)
        if not self._endpoint:
            raise TransportError("no 'endpoint' event within %ss" % self.timeout)
        return self

    def close(self):
        self._stop.set()
        if self._stream is not None:
            try:
                self._stream.close()
            except Exception:
                pass

    def call(self, method, params=None):
        self._id += 1
        payload = {"jsonrpc": "2.0", "id": self._id, "method": method}
        if params is not None:
            payload["params"] = params
        url = urllib.parse.urljoin(self.base, self._endpoint)
        req = urllib.request.Request(url, data=json.dumps(payload).encode(), method="POST")
        req.add_header("Content-Type", "application/json")
        req.add_header("Authorization", "Bearer %s" % self.token)
        req.add_header("MCP-Protocol-Version", self.revision)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout, context=self._ctx) as resp:
                self.last_response_headers = dict(resp.headers.items())
                resp.read()
        except urllib.error.HTTPError as error:
            raise TransportError("POST %s -> HTTP %s: %s"
                                 % (url, error.code, error.read().decode()[:200])) from error
        deadline = time.monotonic() + self.timeout
        while time.monotonic() < deadline:
            try:
                raw = self._messages.get(timeout=1)
            except queue.Empty:
                if self._pump_done.is_set() and self._messages.empty():
                    raise TransportError(
                        "SSE stream ended before a reply to id=%s arrived%s"
                        % (self._id, ": %s" % self._pump_error if self._pump_error else ""))
                continue
            message = json.loads(raw)
            candidates = message if isinstance(message, list) else [message]
            for item in candidates:
                if item.get("id") == self._id:
                    return item
        raise TransportError("no SSE reply for id=%s within %ss" % (self._id, self.timeout))


def _tool_payload(response):
    result = response.get("result") or {}
    if isinstance(result.get("structuredContent"), dict):
        return result["structuredContent"]
    for block in result.get("content") or []:
        if block.get("type") == "text":
            try:
                return json.loads(block["text"])
            except (ValueError, KeyError):
                continue
    return {}


def _rpc_error(response):
    error = response.get("error")
    if not error:
        return ""
    return "%s %s" % (error.get("code"), error.get("message"))


class Scenario:
    def __init__(self, transport, revision, args):
        self.t = transport
        self.revision = revision
        self.args = args
        self.results = []

    def record(self, step, status, detail="", data=None):
        result = Result(step, status, detail, data)
        self.results.append(result)
        print(result, flush=True)
        return result

    def run(self):
        try:
            self.t.open()
        except TransportError as error:
            self.record("1. connect + initialize", FAIL, str(error))
            return self.results
        try:
            if self.step_initialize():
                self.step_tools_list()
                self.step_search_records()
                self.step_read_group()
                self.step_write_cycle()
        except TransportError as error:
            self.record("transport", FAIL, str(error))
        finally:
            self.t.close()
        return self.results

    def step_initialize(self):
        response = self.t.call("initialize", {
            "protocolVersion": self.revision,
            "capabilities": {},
            "clientInfo": {"name": "pyb-client-matrix-harness", "version": "1.0"},
        })
        if response.get("error"):
            self.record("1. connect + initialize", FAIL, _rpc_error(response))
            return False
        result = response.get("result") or {}
        negotiated = result.get("protocolVersion")
        if negotiated != self.revision:
            self.record("1. connect + initialize", FAIL,
                        "negotiated %r, expected %r" % (negotiated, self.revision))
            return False
        header = self.t.last_response_headers.get("MCP-Protocol-Version")
        detail = "negotiated %s" % negotiated
        if header and header != self.revision:
            self.record("1. connect + initialize", FAIL,
                        "body says %s but MCP-Protocol-Version header says %s"
                        % (negotiated, header))
            return False
        if header:
            detail += "; header echo ok"
        caps = ", ".join(sorted((result.get("capabilities") or {}).keys())) or "none"
        self.record("1. connect + initialize", PASS, detail + "; capabilities: " + caps,
                    data={"capabilities": result.get("capabilities")})
        return True

    def step_tools_list(self):
        response = self.t.call("tools/list", {})
        if response.get("error"):
            return self.record("2. tools/list + schemas", FAIL, _rpc_error(response))
        tools = (response.get("result") or {}).get("tools") or []
        by_name = {tool.get("name"): tool for tool in tools}
        missing = [name for name in PARITY_READ_TOOLS if name not in by_name]
        if missing:
            return self.record("2. tools/list + schemas", FAIL,
                               "%d tools listed, missing parity reads: %s"
                               % (len(tools), ", ".join(missing)))
        bad = []
        for tool in tools:
            schema = tool.get("inputSchema")
            if not isinstance(schema, dict) or schema.get("type") != "object" \
                    or not isinstance(schema.get("properties"), dict):
                bad.append(tool.get("name"))
        if bad:
            return self.record("2. tools/list + schemas", FAIL,
                               "invalid inputSchema on: %s" % ", ".join(sorted(bad)[:10]))
        return self.record("2. tools/list + schemas", PASS,
                           "%d tools, all parity reads present, all schemas valid"
                           % len(tools), data={"tool_count": len(tools)})

    def step_search_records(self):
        response = self.t.call("tools/call", {
            "name": "search_records",
            "arguments": {"model": "res.partner", "fields": ["id", "display_name"], "limit": 5},
        })
        if response.get("error"):
            return self.record("3. search_records res.partner limit 5", FAIL,
                               _rpc_error(response))
        payload = _tool_payload(response)
        rows = payload.get("records") or payload.get("rows") or []
        if not rows:
            return self.record("3. search_records res.partner limit 5", FAIL,
                               "no rows returned: %s" % json.dumps(payload)[:200])
        return self.record("3. search_records res.partner limit 5", PASS,
                           "%d row(s)" % len(rows))

    def step_read_group(self):
        response = self.t.call("tools/call", {
            "name": "read_group",
            "arguments": {"model": "sale.order", "groupby": ["user_id"],
                          "aggregates": ["__count", "amount_total:sum"]},
        })
        if response.get("error"):
            message = _rpc_error(response)
            if "sale.order" in message or "Unknown model" in message:
                return self.record("4. read_group sale.order by user_id", SKIP,
                                   "sale not installed on this database")
            return self.record("4. read_group sale.order by user_id", FAIL, message)
        payload = _tool_payload(response)
        groups = payload.get("groups")
        if groups is None:
            return self.record("4. read_group sale.order by user_id", FAIL,
                               "no 'groups' key: %s" % json.dumps(payload)[:200])
        return self.record("4. read_group sale.order by user_id", PASS,
                           "%d group(s)" % len(groups))

    def step_write_cycle(self):
        if self.args.no_write:
            return self.record("5. create_records -> diff -> commit", SKIP,
                               "--no-write given")
        name = "%s %s" % (self.args.write_name_prefix, time.strftime("%Y%m%d-%H%M%S"))
        response = self.t.call("tools/call", {
            "name": "create_records",
            "arguments": {"model": "res.partner", "values": [{"name": name}]},
        })
        if response.get("error"):
            return self.record("5. create_records -> diff -> commit", FAIL,
                               _rpc_error(response))
        payload = _tool_payload(response)
        status = payload.get("status")
        changeset_id = payload.get("changeset_id")
        if status == "approval_required":
            preview = payload.get("preview")
            detail = ("policy requires approval (correct for a restricted key); "
                      "change-set %s, preview %s"
                      % (changeset_id, "present" if preview else "MISSING"))
            self.record("5. create_records -> diff -> commit", PASS if preview else FAIL,
                        detail, data={"changeset_id": changeset_id})
        elif status == "applied":
            created = ((payload.get("result") or {}).get("created_ids")
                       or payload.get("created_ids") or [])
            self.record("5. create_records -> diff -> commit", PASS,
                        "committed as change-set %s, created %s" % (changeset_id, created),
                        data={"changeset_id": changeset_id, "created_ids": created})
            self._cleanup(created)
        else:
            return self.record("5. create_records -> diff -> commit", FAIL,
                               "unexpected status %r: %s" % (status, json.dumps(payload)[:200]))
        self.record("5b. Undo the change-set", MANUAL,
                    "Undo is deliberately absent from the tool catalogue on every "
                    "surface - press Undo on change-set %s in AI Changes and confirm "
                    "the record is gone." % changeset_id)

    def _cleanup(self, created_ids):
        if not created_ids or self.args.no_cleanup:
            return
        response = self.t.call("tools/call", {
            "name": "delete_records",
            "arguments": {"model": "res.partner", "ids": list(created_ids)},
        })
        if response.get("error"):
            return self.record("5a. clean up the created record", FAIL,
                               "%s - delete res.partner %s by hand"
                               % (_rpc_error(response), created_ids))
        payload = _tool_payload(response)
        if payload.get("status") == "applied":
            return self.record("5a. clean up the created record", PASS,
                               "deleted %s" % (created_ids,))
        return self.record("5a. clean up the created record", MANUAL,
                           "delete returned %r - remove res.partner %s by hand"
                           % (payload.get("status"), created_ids))


def check_prm(base_url, public_url, insecure=False, timeout=15):
    results = []
    url = base_url.rstrip("/") + "/.well-known/oauth-protected-resource"
    ctx = ssl._create_unverified_context() if insecure else None
    try:
        req = urllib.request.Request(url, method="GET")
        with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:
            document = json.loads(resp.read().decode())
    except urllib.error.HTTPError as error:
        body = error.read().decode()[:200]
        results.append(Result("6. PRM served", FAIL, "HTTP %s: %s" % (error.code, body)))
        return results
    except (urllib.error.URLError, ValueError) as error:
        results.append(Result("6. PRM served", FAIL, str(error)))
        return results

    results.append(Result("6. PRM served", PASS, url))
    resource = document.get("resource")
    expected = public_url or (base_url.rstrip("/") + "/mcp")
    if not resource:
        results.append(Result("6a. PRM resource exact match", FAIL, "no 'resource' key"))
    elif resource != expected:
        results.append(Result(
            "6a. PRM resource exact match", FAIL,
            "PRM says %r, clients will be given %r - byte-for-byte mismatch, "
            "'add by URL' will fail. Set mcp_server_pyb.public_url." % (resource, expected)))
    else:
        results.append(Result("6a. PRM resource exact match", PASS, resource))
    servers = document.get("authorization_servers") or []
    results.append(Result(
        "6b. authorization_servers advertised",
        PASS if servers else FAIL,
        ", ".join(servers) if servers else "empty - DCR clients have nowhere to register"))
    return results


SERVER_OK = "⚙️"
CLIENT_OK = "✅"
CAVEAT = "⚠️"
FAILED = "❌"
UNTESTED = "—"


def verdict(results):
    if any(r.status == FAIL for r in results):
        return FAILED
    if not results:
        return UNTESTED
    if any(r.status == SKIP for r in results):
        return CAVEAT
    return SERVER_OK


def render_markdown(per_revision, prm_results):
    lines = []
    lines.append("<!-- generated by scripts/client_matrix_harness.py on %s -->"
                 % time.strftime("%Y-%m-%d %H:%M:%S"))
    lines.append("")
    lines.append("Server-side verification (no real client involved):")
    lines.append("")
    lines.append("| Revision | Transport | Verdict | Steps |")
    lines.append("|---|---|---|---|")
    for revision, (transport_name, results) in per_revision.items():
        counts = []
        for status in (PASS, FAIL, SKIP, MANUAL):
            hits = sum(1 for r in results if r.status == status)
            if hits:
                counts.append("%d %s" % (hits, status.lower()))
        lines.append("| `%s` | %s | %s | %s |"
                     % (revision, transport_name, verdict(results), ", ".join(counts) or "none"))
    lines.append("")
    lines.append("| OAuth precondition | Verdict | Detail |")
    lines.append("|---|---|---|")
    for result in prm_results:
        mark = {PASS: SERVER_OK, FAIL: FAILED, SKIP: CAVEAT, MANUAL: CAVEAT}[result.status]
        lines.append("| %s | %s | %s |" % (result.step, mark, result.detail.replace("|", "\\|")))
    lines.append("")
    lines.append("Legend: %s verified with the real client · %s server-verified by "
                 "`scripts/client_matrix_harness.py` (no client) · %s works with caveats "
                 "· %s fail · %s not yet tested."
                 % (CLIENT_OK, SERVER_OK, CAVEAT, FAILED, UNTESTED))
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--base-url", default="http://127.0.0.1:8091",
                        help="Odoo base URL (default: %(default)s)")
    parser.add_argument("--token", required=True, help="raw mcp.key bearer token")
    parser.add_argument("--revision", action="append", choices=list(ALL_REVISIONS),
                        help="revision to test (repeatable; default: all three)")
    parser.add_argument("--public-url", default=None,
                        help="the MCP URL clients are given, for the PRM exact-match "
                             "check (default: <base-url>/mcp)")
    parser.add_argument("--no-write", action="store_true",
                        help="skip scenario step 5 (the create/commit cycle)")
    parser.add_argument("--no-cleanup", action="store_true",
                        help="keep the record step 5 creates (to demo Undo by hand)")
    parser.add_argument("--write-name-prefix", default="ZZ MCP matrix harness",
                        help="name for the partner step 5 creates (default: %(default)s)")
    parser.add_argument("--timeout", type=float, default=30.0)
    parser.add_argument("--insecure", action="store_true",
                        help="skip TLS verification (self-signed tunnel certs)")
    parser.add_argument("--markdown-out", default=None, help="write matrix rows here")
    parser.add_argument("--json-out", default=None, help="write the full result set here")
    args = parser.parse_args(argv)

    revisions = args.revision or list(ALL_REVISIONS)
    per_revision = {}
    for revision in revisions:
        cls = SseTransport if revision == REVISION_LEGACY_SSE else HttpTransport
        transport = cls(args.base_url, args.token, revision,
                        timeout=args.timeout, insecure=args.insecure)
        print("\n=== %s over %s ===" % (revision, transport.name), flush=True)
        results = Scenario(transport, revision, args).run()
        per_revision[revision] = (transport.name, results)

    print("\n=== OAuth protected-resource metadata (revision-independent) ===", flush=True)
    prm_results = check_prm(args.base_url, args.public_url, insecure=args.insecure,
                            timeout=args.timeout)
    for result in prm_results:
        print(result, flush=True)

    markdown = render_markdown(per_revision, prm_results)
    print("\n" + markdown, flush=True)
    if args.markdown_out:
        with open(args.markdown_out, "w", encoding="utf-8") as handle:
            handle.write(markdown + "\n")
        print("\nmarkdown -> %s" % args.markdown_out)
    if args.json_out:
        document = {
            "generated": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "base_url": args.base_url,
            "revisions": {rev: {"transport": name,
                                "verdict": verdict(res),
                                "steps": [r.as_dict() for r in res]}
                          for rev, (name, res) in per_revision.items()},
            "oauth_precondition": [r.as_dict() for r in prm_results],
        }
        with open(args.json_out, "w", encoding="utf-8") as handle:
            json.dump(document, handle, indent=2)
        print("json -> %s" % args.json_out)

    failed = sum(1 for _n, res in per_revision.values() for r in res if r.status == FAIL)
    failed += sum(1 for r in prm_results if r.status == FAIL)
    print("\n%d failing check(s)." % failed)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
