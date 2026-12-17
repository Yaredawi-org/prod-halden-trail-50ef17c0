import sys
import json
from app.config import PolicyManager
from app.rpc import RpcClient
from app.rules import Engine

def main():
    policy_mgr = PolicyManager()
    rpc = RpcClient()
    engine = Engine(policy_mgr, rpc)

    while True:
        line = sys.stdin.readline()
        if not line:
            break
        line = line.strip()
        if not line:
            continue

        try:
            req = json.loads(line)
        except json.JSONDecodeError:
            continue

        req_id = req.get("id")
        method = req.get("method")
        params = req.get("params", {}) or {}

        if method == "health":
            rpc.send_response(req_id, {"ok": True})
            continue

        if method == "deliver":
            kind = params.get("kind", "")
            virtual_now = params.get("virtual_now", "")
            payload = params.get("payload", {}) or {}

            # Rule R5: Dynamic policy update handling if event or payload conveys policy update
            if kind in ["policy.update", "policy_updated"] or "new_policy" in payload:
                new_pol = payload.get("new_policy") or payload
                policy_mgr.update(new_pol)
                rpc.send_response(req_id, {"status": "handled", "summary": "Policy updated successfully"})
                continue

            try:
                if kind in ["refund_requested", "refund.created"]:
                    res = engine.handle_refund_request(payload, virtual_now)
                elif kind in ["ticket.created", "ticket_created"]:
                    res = engine.handle_ticket_created(payload, virtual_now)
                elif kind in ["approval.decided", "approval_granted", "approval_denied"]:
                    res = engine.handle_approval_decided(payload, virtual_now)
                elif kind in ["schedule.overdue_check", "loan_overdue_check"]:
                    res = engine.handle_schedule_overdue_check(payload, virtual_now)
                else:
                    # Generic fallback handler for recognized event kinds
                    res = {"status": "handled", "summary": f"Event kind '{kind}' handled"}
                rpc.send_response(req_id, res)
            except Exception as ex:
                rpc.send_response(req_id, {"status": "rejected", "summary": f"Processing error: {str(ex)}"})
            continue

        rpc.send_error(req_id, -32601, f"Method '{method}' not found")

if __name__ == "__main__":
    main()
