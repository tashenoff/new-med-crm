"""Refund amount from a booking source; the original receipt stays intact."""
from services.accounting_ledger_service import money
from fastapi import HTTPException

def refunded_amount(appointment):
    amount = money(appointment.get("deposit_refunded_kzt") or 0, "refunded booking deposit")
    if amount and "deposit_report_events" in appointment:
        events = [e for e in appointment["deposit_report_events"] if e.get("kind") == "appointment_deposit_refund"]
        if len(events) != 1 or money(-events[0]["amount_kzt"], "refund event") != amount:
            raise HTTPException(409, "Inconsistent booking refund history")
    return amount
