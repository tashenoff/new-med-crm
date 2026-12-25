"""Finance and payroll: existing wire names, scopes, calculations and DTOs."""
from .. import amounts_due, breakdown, contract, payroll, services_rendered
from ..tool_spec import ToolSpec

FINANCE_TOOL = "get_finance_summary"
BREAKDOWN_TOOL = "get_finance_breakdown"
AMOUNTS_DUE_TOOL = "get_amounts_due"
SERVICES_RENDERED_TOOL = "get_services_rendered"
PAYROLL_TOOL = "get_payroll_summary"

TOOLS = (
    ToolSpec(FINANCE_TOOL, "finance", contract.PATH, contract.SCOPE, "finance_view",
        "Gross recorded direct service receipts and plan advances in KZT by occurred_at, inclusive local dates in Asia/Bishkek. "
        "Not total clinic cashflow, profit, refunds or payroll. Missing source coverage returns an error without amounts.",
        contract.Envelope, contract.MAX_RESPONSE_BYTES, ".api", "create_router", "finance"),
    ToolSpec(BREAKDOWN_TOOL, "finance", breakdown.PATH, breakdown.SCOPE, breakdown.PERMISSION,
        "Same gross recorded receipts metric as get_finance_summary, broken down by Asia/Bishkek day and event kind. "
        "Missing source coverage returns an error without amounts.",
        breakdown.FinanceBreakdownEnvelope, breakdown.MAX_RESPONSE_BYTES, ".breakdown_api", "create_breakdown_router", "finance"),
    ToolSpec(AMOUNTS_DUE_TOOL, "finance", amounts_due.PATH, amounts_due.SCOPE, amounts_due.PERMISSION,
        "Clinic-level treatment-plan amounts due in KZT. Opaque plan ids only; no patient PII. "
        "Legacy or incomplete plan balances return an error without amounts.",
        amounts_due.AmountsDueEnvelope, amounts_due.MAX_RESPONSE_BYTES, ".amounts_due_api", "create_amounts_due_router", "amounts_due"),
    ToolSpec(SERVICES_RENDERED_TOOL, "finance", services_rendered.PATH, services_rendered.SCOPE, services_rendered.PERMISSION,
        "Clinic services rendered aggregated by service_name for inclusive Asia/Bishkek dates by plan created_at. "
        "Uses payment_status and proportional paid_amount; no patient PII; does not require ledger completeness.",
        services_rendered.ServicesRenderedEnvelope, services_rendered.MAX_RESPONSE_BYTES, ".services_rendered_api", "create_services_rendered_router", "services_rendered"),
    ToolSpec(PAYROLL_TOOL, "finance", payroll.PATH, payroll.SCOPE, payroll.PERMISSION,
        "Accrued doctor compensation using existing SalaryService with inclusive Asia/Bishkek dates. "
        "Separate payroll scope required. Doctor IDs and accrued KZT only; paid/outstanding are unavailable, never inferred.",
        payroll.PayrollEnvelope, contract.MAX_RESPONSE_BYTES, ".payroll_api", "create_payroll_router", "payroll"),
)
