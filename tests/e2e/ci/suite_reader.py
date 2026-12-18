"""Read-only exact evidence collector, adapted from the verified local runner.

The CI credential must be a designated PAT. Suite CI tokens cannot use MCP.
Never retain remote payloads or interpolate remote errors into logs.
"""
import json
import urllib.request


class RejectRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, message, headers, new_url):
        return None


class SuiteReader:
    ALLOWED = {"list_runs", "get_run", "list_run_test_cases", "get_execution_details", "list_test_cases", "list_global_variables"}

    def __init__(self, token, suite):
        self.suite = suite
        self.opener = urllib.request.build_opener(RejectRedirect)
        self.headers = {"personal-access-token": token, "Content-Type": "application/json",
                        "Accept": "application/json, text/event-stream"}
        self.request_id = 0
        init = self.request("initialize", {"protocolVersion": "2025-03-26", "capabilities": {},
                            "clientInfo": {"name": "wekan-ci-evidence", "version": "1"}})
        self.headers["MCP-Protocol-Version"] = init["protocolVersion"]
        self.request("notifications/initialized", {}, notification=True)
        self.schemas = {}
        cursor = None
        while True:
            response = self.request("tools/list", {"cursor": cursor} if cursor else {})
            self.schemas.update({x["name"]: x for x in response["tools"] if x["name"] in self.ALLOWED})
            cursor = response.get("nextCursor")
            if not cursor:
                break

    def request(self, method, arguments, notification=False):
        self.request_id += 1
        body = {"jsonrpc": "2.0", "method": method, "params": arguments}
        if not notification:
            body["id"] = self.request_id
        req = urllib.request.Request("https://api2.testrigor.com/api/v1/mcp", json.dumps(body).encode(), headers=self.headers)
        with self.opener.open(req, timeout=30) as response:
            session = response.headers.get("mcp-session-id")
            if session:
                self.headers["mcp-session-id"] = session
            if notification:
                return None
            if response.headers.get_content_type() == "text/event-stream":
                messages = (json.loads(line[5:]) for line in response if line.startswith(b"data:"))
                reply = next((x for x in messages if x.get("id") == self.request_id), {})
            else:
                reply = json.load(response)
        if reply.get("id") != self.request_id or "result" not in reply or reply.get("error"):
            raise ValueError("MCP response rejected")
        return reply["result"]

    def call(self, name, **arguments):
        schema = self.schemas.get(name)
        if (not schema or schema.get("annotations", {}).get("readOnlyHint") is not True
                or arguments.get("testSuiteId") != self.suite):
            raise ValueError("read-only suite contract rejected")
        expected = schema["inputSchema"]
        if not set(expected.get("required", ())) <= arguments.keys() <= expected["properties"].keys():
            raise ValueError("MCP argument contract changed")
        reply = self.request("tools/call", {"name": name, "arguments": arguments})
        if reply.get("isError"):
            raise ValueError("read-only MCP call rejected")
        if "structuredContent" in reply:
            return reply["structuredContent"]
        payload = [json.loads(x["text"]) for x in reply.get("content", []) if x["type"] == "text"]
        if len(payload) != 1:
            raise ValueError("unexpected MCP payload")
        return payload[0]
