import sys
import json
import uuid
from typing import Any, Dict, Optional

class RpcClient:
    def __init__(self):
        self.counter = 0

    def send_response(self, req_id: Any, result: Dict[str, Any]) -> None:
        msg = {"id": req_id, "result": result}
        sys.stdout.write(json.dumps(msg) + "\n")
        sys.stdout.flush()

    def send_error(self, req_id: Any, code: int, message: str) -> None:
        msg = {"id": req_id, "error": {"code": code, "message": message}}
        sys.stdout.write(json.dumps(msg) + "\n")
        sys.stdout.flush()

    def call_tool(self, tool_name: str, arguments: Dict[str, Any], idempotency_key: Optional[str] = None) -> Dict[str, Any]:
        self.counter += 1
        call_id = f"call-{self.counter}-{uuid.uuid4().hex[:8]}"
        params: Dict[str, Any] = {
            "tool_name": tool_name,
            "arguments": arguments
        }
        if idempotency_key is not None:
            params["idempotency_key"] = idempotency_key

        msg = {
            "id": call_id,
            "method": "world.call",
            "params": params
        }
        sys.stdout.write(json.dumps(msg) + "\n")
        sys.stdout.flush()

        # Read tool response
        line = sys.stdin.readline()
        if not line:
            raise RuntimeError("EOF received while awaiting tool call response")
        resp = json.loads(line)
        if "error" in resp and resp["error"]:
            raise RuntimeError(f"Tool call {tool_name} failed: {resp['error']}")
        return resp.get("result", {})
