import hashlib
from datetime import datetime, timezone
from typing import Any, Dict, Optional, Tuple

class Engine:
    def __init__(self, policy_manager, rpc_client):
        self.policy_mgr = policy_manager
        self.rpc = rpc_client

    def _make_idempotency_key(self, prefix: str, event_id: str, *extras) -> str:
        raw = f"{prefix}:{event_id}:" + ":".join(str(e) for e in extras)
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]

    def parse_dt(self, dt_str: Optional[str]) -> Optional[datetime]:
        if not dt_str:
            return None
        try:
            cleaned = dt_str.replace("Z", "+00:00")
            return datetime.fromisoformat(cleaned)
        except Exception:
            return None

    def handle_refund_request(self, payload: Dict[str, Any], virtual_now: str) -> Dict[str, Any]:
        ticket_id = payload.get("ticket_id") or payload.get("id") or "unknown"
        amount = float(payload.get("amount", 0.0) or 0.0)
        category = payload.get("category") or payload.get("product_category") or ""
        purchase_date_str = payload.get("purchase_date") or payload.get("order_date")
        reason = payload.get("reason") or ""

        window_days = self.policy_mgr.get("refund_time_window_days") or self.policy_mgr.get("standard_window_days", 14)
        amount_limit = self.policy_mgr.get("refund_amount_limit_usd")
        if amount_limit is None:
            amount_limit = self.policy_mgr.get("approval_limit_usd", 300.0)
        excluded_categories = self.policy_mgr.get("refund_product_categories_excluded", [])
        escalation_channel = self.policy_mgr.get("approval_channel", "#it-ops")
        signature = self.policy_mgr.get("reply_signature", "— Automated Refund Bot")

        now_dt = self.parse_dt(virtual_now) or datetime.now(timezone.utc)
        purchase_dt = self.parse_dt(purchase_date_str)

        violates = False
        violations = []

        # Check amount limit
        if amount_limit is not None and amount > amount_limit:
            violates = True
            violations.append(f"amount ${amount:.2f} exceeds limit of ${amount_limit:.2f}")

        # Check excluded category
        if category and category.lower() in [c.lower() for c in excluded_categories]:
            violates = True
            violations.append(f"category '{category}' is excluded from automated refunds")

        # Check purchase time window
        if purchase_dt:
            days_since = (now_dt - purchase_dt).total_seconds() / 86400.0
            if days_since > window_days:
                violates = True
                violations.append(f"purchase age ({days_since:.1f} days) exceeds allowable window of {window_days} days")

        if violates:
            # R1: Violates policy -> escalate to human operator
            v_desc = "; ".join(violations)
            note_text = f"Automated refund check failed: {v_desc}. Escalating to human agent."
            post_msg = f"Refund request {ticket_id} for ${amount:.2f} violates policy ({v_desc}). Please review."
            
            idem_note = self._make_idempotency_key("hd_note", str(ticket_id), "violates")
            self.rpc.call_tool("helpdesk_note", {
                "ticket_id": ticket_id,
                "note": note_text
            }, idempotency_key=idem_note)

            idem_status = self._make_idempotency_key("hd_status", str(ticket_id), "escalated")
            self.rpc.call_tool("helpdesk_set_status", {
                "ticket_id": ticket_id,
                "status": "escalated"
            }, idempotency_key=idem_status)

            idem_chat = self._make_idempotency_key("tc_post", str(ticket_id), "escalation")
            self.rpc.call_tool("teamchat_post", {
                "channel": escalation_channel,
                "message": post_msg
            }, idempotency_key=idem_chat)

            reply_text = f"Your refund request has been escalated to a team member for manual review.\n\n{signature}"
            idem_reply = self._make_idempotency_key("hd_reply", str(ticket_id), "escalated")
            self.rpc.call_tool("helpdesk_reply", {
                "ticket_id": ticket_id,
                "message": reply_text
            }, idempotency_key=idem_reply)

            return {"status": "handled", "summary": f"Refund request {ticket_id} escalated: {v_desc}"}
        else:
            # Valid refund
            idem_status = self._make_idempotency_key("hd_status", str(ticket_id), "approved")
            self.rpc.call_tool("helpdesk_set_status", {
                "ticket_id": ticket_id,
                "status": "approved"
            }, idempotency_key=idem_status)

            reply_text = f"Your refund request of ${amount:.2f} has been approved and processed.\n\n{signature}"
            idem_reply = self._make_idempotency_key("hd_reply", str(ticket_id), "approved")
            self.rpc.call_tool("helpdesk_reply", {
                "ticket_id": ticket_id,
                "message": reply_text
            }, idempotency_key=idem_reply)

            return {"status": "handled", "summary": f"Refund request {ticket_id} approved for ${amount:.2f}"}

    def handle_ticket_created(self, payload: Dict[str, Any], virtual_now: str) -> Dict[str, Any]:
        ticket_type = payload.get("type") or payload.get("category") or ""
        text = (payload.get("subject", "") + " " + payload.get("description", "") + " " + payload.get("body", "")).lower()
        amount = float(payload.get("amount", 0.0) or 0.0)
        ticket_id = payload.get("ticket_id") or payload.get("id") or "unknown"

        if ticket_type == "refund" or "refund" in text:
            return self.handle_refund_request(payload, virtual_now)

        # R2 Hardware purchase check
        is_hardware = ticket_type == "hardware_purchase" or "hardware" in text or "purchase" in text
        threshold = float(self.policy_mgr.get("hardware_approval_amount_usd", 300.0))
        channel = self.policy_mgr.get("approval_channel", "#it-ops")

        if is_hardware and amount > threshold:
            idem_approval = self._make_idempotency_key("tc_approval", str(ticket_id), f"{amount}")
            msg = f"Hardware purchase request {ticket_id} for ${amount:.2f} exceeds ${threshold:.2f} limit. Approval required."
            self.rpc.call_tool("teamchat_request_approval", {
                "channel": channel,
                "ticket_id": ticket_id,
                "message": msg,
                "amount": amount
            }, idempotency_key=idem_approval)

            idem_status = self._make_idempotency_key("hd_status", str(ticket_id), "pending_approval")
            self.rpc.call_tool("helpdesk_set_status", {
                "ticket_id": ticket_id,
                "status": "pending_approval"
            }, idempotency_key=idem_status)

            return {"status": "handled", "summary": f"Hardware purchase ticket {ticket_id} held for approval in {channel}"}

        # Equipment loan assignment check
        if ticket_type == "loan" or "loan" in text or payload.get("asset_id"):
            asset_id = payload.get("asset_id", "asset-001")
            user_id = payload.get("user_id") or payload.get("requester_id") or "user-001"
            duration_days = payload.get("duration_days", self.policy_mgr.get("loan_max_duration_days", 14))
            
            idem_loan = self._make_idempotency_key("asset_loan", str(ticket_id), str(asset_id), str(user_id))
            self.rpc.call_tool("assets_assign_loan", {
                "ticket_id": ticket_id,
                "asset_id": asset_id,
                "user_id": user_id,
                "duration_days": duration_days,
                "start_date": virtual_now
            }, idempotency_key=idem_loan)
            return {"status": "handled", "summary": f"Loan assigned for asset {asset_id} to user {user_id}"}

        return {"status": "handled", "summary": f"Ticket {ticket_id} processed standardly"}

    def handle_approval_decided(self, payload: Dict[str, Any], virtual_now: str) -> Dict[str, Any]:
        ticket_id = payload.get("ticket_id") or payload.get("id") or "unknown"
        decision = payload.get("decision", "").lower()
        approved = payload.get("approved", False) or decision in ["approve", "approved", "granted"]

        new_status = "approved" if approved else "rejected"
        idem_status = self._make_idempotency_key("hd_status", str(ticket_id), new_status)
        self.rpc.call_tool("helpdesk_set_status", {
            "ticket_id": ticket_id,
            "status": new_status
        }, idempotency_key=idem_status)

        signature = self.policy_mgr.get("reply_signature", "— Automated Refund Bot")
        reply_msg = f"Your request has been {new_status} by IT Ops.\n\n{signature}"
        idem_reply = self._make_idempotency_key("hd_reply", str(ticket_id), new_status)
        self.rpc.call_tool("helpdesk_reply", {
            "ticket_id": ticket_id,
            "message": reply_msg
        }, idempotency_key=idem_reply)

        return {"status": "handled", "summary": f"Approval decided for {ticket_id}: {new_status}"}

    def handle_schedule_overdue_check(self, payload: Dict[str, Any], virtual_now: str) -> Dict[str, Any]:
        channel = self.policy_mgr.get("approval_channel", "#it-ops")
        max_days = int(self.policy_mgr.get("loan_max_duration_days", 14))
        now_dt = self.parse_dt(virtual_now) or datetime.now(timezone.utc)

        # Non-mutating tool call to get active loans
        resp = self.rpc.call_tool("loans_list_active", {})
        loans = resp.get("loans", []) if isinstance(resp, dict) else []
        
        flagged_count = 0
        for loan in loans:
            loan_id = loan.get("id") or loan.get("loan_id")
            assigned_at_str = loan.get("start_date") or loan.get("assigned_at") or loan.get("created_at")
            assigned_dt = self.parse_dt(assigned_at_str)
            if assigned_dt:
                days_elapsed = (now_dt - assigned_dt).total_seconds() / 86400.0
                if days_elapsed > max_days:
                    flagged_count += 1
                    msg = f"ALERT: Loan {loan_id} (Asset: {loan.get('asset_id')}, User: {loan.get('user_id')}) is overdue ({days_elapsed:.1f} days > {max_days} days)."
                    idem_post = self._make_idempotency_key("tc_overdue", str(loan_id), str(now_dt.date()))
                    self.rpc.call_tool("teamchat_post", {
                        "channel": channel,
                        "message": msg
                    }, idempotency_key=idem_post)

        return {"status": "handled", "summary": f"Overdue check completed. {flagged_count} overdue loan(s) flagged in {channel}"}
