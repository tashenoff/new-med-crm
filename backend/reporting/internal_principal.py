"""Request-local identity for an internal reviewed REST call only.

An external request can never establish this context. No long-lived JWT is issued.
The ephemeral bearer is accepted only in the same context and never returned.
"""
from contextvars import ContextVar
from contextlib import contextmanager
from hmac import compare_digest
import secrets

_principal = ContextVar("medcrm_portal_principal", default=None)


@contextmanager
def internal_principal(user, *, clinic_cash=False, warehouse_preparation=False):
    token = secrets.token_urlsafe(32)
    marker = _principal.set((token, user, clinic_cash, warehouse_preparation))
    try:
        yield token
    finally:
        _principal.reset(marker)


def get_internal_user(credential):
    context = _principal.get()
    if context is not None and isinstance(credential, str) and compare_digest(credential, context[0]):
        return context[1].model_copy(deep=True)
    return None


def clinic_cash_allowed(user):
    """True only for an explicitly granted, request-local cash report call."""
    context = _principal.get()
    return bool(context and context[2] and context[1].id == user.id)


def warehouse_preparation_allowed(user):
    context = _principal.get()
    return bool(context and context[3] and context[1].id == user.id)
