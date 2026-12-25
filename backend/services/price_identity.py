"""Shared price identity: name, category, and laboratory boundary."""


def service_price_identity(service):
    category = service.get("category") or None
    identity = {"service_name": service["service_name"],
                "category": category if category else {"$in": [None, ""]}}
    if service.get("laboratory_id"):
        identity["laboratory_id"] = service["laboratory_id"]
    else:
        identity["laboratory_id"] = {"$in": [None, ""]}
        identity["laboratory_name"] = {"$in": [None, ""]}
    return identity
