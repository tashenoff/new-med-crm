"""Resolve the deposit method from the existing, active payment-type directory."""
from fastapi import HTTPException


async def deposit_payment_fields(db, payment_type_id):
    if not isinstance(payment_type_id, str) or not payment_type_id.strip():
        raise HTTPException(422, "Выберите способ оплаты депозита")
    selection = await db.payment_types.find_one(
        {"id": payment_type_id.strip(), "is_active": True}, {"id": 1, "name": 1}
    )
    if not selection or not isinstance(selection.get("name"), str) or not selection["name"].strip():
        raise HTTPException(422, "Способ оплаты депозита недоступен. Выберите действующий способ.")
    return {"payment_type_id": selection["id"], "payment_type_name": selection["name"].strip()}
