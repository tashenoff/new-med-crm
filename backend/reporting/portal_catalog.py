"""Reviewed business resources for individually scoped MCP connections.

No route is discovered from client input. Raw queries, files, webhooks,
credentials, destructive settings operations and uncontrolled sends are absent.
"""
from dataclasses import dataclass
from types import MappingProxyType
from .catalog_mutations import Mutation, LAB_TARGETS, PRICE_TARGETS, DIRECTORY_TARGETS, ROOM_TARGETS, DOCTOR_RATE_TARGETS

PORTAL_ACCESS_PATH = "/api/reporting/portal/access"
PORTAL_CALL_PATH = "/api/reporting/portal/call"
PORTAL_TOKEN_PREFIX = "mcpk_"
REPLY_TOOL = "reply_whatsapp"


@dataclass(frozen=True)
class Section:
    key: str
    group: str
    title: str
    permissions: tuple[str, ...]
    resources: dict[str, str]
    action: bool = False
    mutation: Mutation | None = None

    @property
    def tool_name(self):
        return self.mutation.tool if self.mutation else (REPLY_TOOL if self.action else "read_" + self.key)

    @property
    def action_kind(self):
        return self.mutation.operation if self.mutation else ("reply" if self.action else "read")

    @property
    def description(self):
        if self.mutation:
            return self.mutation.description
        if self.action:
            return ("Reply through the clinic's existing WhatsApp/Wazzup connection to an existing inbound "
                    "message ID. Sends a real customer message; only when explicitly granted. "
                    "One reply per inbound message; retry never sends twice.")
        return f"Read {self.title}. Resources: " + "; ".join(
            f"{name} ({path})" for name, path in self.resources.items()
        ) + ". Use resource catalog for parameter names. Supply path values and supported query filters. No arbitrary URLs."

    @property
    def schema(self):
        if self.mutation:
            return self.mutation.schema
        if self.action:
            return {"type": "object", "additionalProperties": False,
                "properties": {"message_id": {"type": "string", "minLength": 1, "maxLength": 200},
                               "text": {"type": "string", "minLength": 1, "maxLength": 2000}},
                "required": ["message_id", "text"]}
        return {"type": "object", "additionalProperties": False,
            "properties": {"resource": {"type": "string", "enum": ["catalog", *self.resources]},
                           "path": {"type": "object", "additionalProperties": {"type": "string"}},
                           "query": {"type": "object", "additionalProperties": {"type": ["string", "integer", "boolean"]}}},
            "required": ["resource"]}


def section(key, group, title, required_permissions, **resources):
    return Section(key, group, title, tuple(required_permissions.split()), MappingProxyType(resources))


def mutation_sections(key, group, title, targets, permission_family):
    return tuple(Section(
        f"{key}_{operation}", group, f"{operation.capitalize()} {title}",
        (permission_family + "_view", permission_family + ("_delete" if operation == "delete" else "_edit")),
        MappingProxyType({}), True, Mutation(f"{verb}_{key}", operation, targets)
    ) for operation, verb in (("create", "create"), ("edit", "update"), ("delete", "delete")))


SECTIONS = (
    section("patients", "HMS", "Patients and medical records", "patients_view",
        patients="/api/patients", patient="/api/patients/{patient_id}", statistics="/api/patients/stats",
        consultations="/api/patients/{patient_id}/consultation-sheets", consultation="/api/consultation-sheets/{sheet_id}",
        treatment_plans="/api/patients/{patient_id}/treatment-plans", plan="/api/treatment-plans/{plan_id}",
        plan_consultation="/api/treatment-plans/{plan_id}/consultation", documents="/api/patients/{patient_id}/documents",
        consent="/api/patients/{patient_id}/terms-status", diagnoses="/api/icd10/search"),
    section("calendar", "HMS", "Calendar, appointments and schedules", "calendar_view",
        appointments="/api/appointments", appointment="/api/appointments/{appointment_id}",
        creation_statistics="/api/appointments/creation-statistics",
        available_doctors="/api/doctors/available/{appointment_date}", rooms="/api/rooms",
        room_schedule="/api/rooms/{room_id}/schedule", doctor_schedule="/api/doctors/{doctor_id}/schedule",
        doctor_month="/api/doctors/{doctor_id}/schedule-month", doctor_period="/api/doctors/{doctor_id}/schedule-period"),
    section("doctors", "HMS", "Doctors and specialists", "doctors_view",
        doctors="/api/doctors", doctor="/api/doctors/{doctor_id}"),
    section("directories", "HMS", "Price lists, services, specialties, laboratories and payment types", "directory_view",
        prices="/api/service-prices", services="/api/services", categories="/api/service-categories",
        specialties="/api/specialties", laboratories="/api/laboratories", laboratory="/api/laboratories/{laboratory_id}",
        payment_types="/api/payment-types", import_history="/api/price-import/history"),
    section("laboratories", "Laboratory", "Laboratories and their linked price services", "directory_view",
        laboratories="/api/laboratories", laboratory="/api/laboratories/{laboratory_id}",
        laboratory_services="/api/laboratories/{laboratory_id}/services",
        statistics="/api/laboratories/statistics/all", price_statistics="/api/service-prices/statistics/lab"),
    *mutation_sections("laboratory", "Laboratory", "laboratory or linked laboratory service", LAB_TARGETS, "directory"),
    section("price_list", "Price", "Service prices and packages", "directory_view",
        prices="/api/service-prices", categories="/api/service-categories"),
    *mutation_sections("price", "Price", "service price", PRICE_TARGETS, "directory"),
    *mutation_sections("directory", "Directories", "clinical directory entry", DIRECTORY_TARGETS, "directory"),
    *mutation_sections("room", "Directories", "clinic room", ROOM_TARGETS, "calendar"),
    section("statistics", "HMS", "Clinical and service statistics", "statistics_view patients_view",
        treatment_plans="/api/treatment-plans/statistics", patient_treatment="/api/treatment-plans/statistics/patients",
        doctors="/api/doctors/statistics", individual_doctor="/api/doctors/statistics/individual"),
    section("loyalty", "HMS", "Loyalty and bonuses", "loyalty_view",
        settings="/api/loyalty/settings", patient_bonus="/api/loyalty/bonus/patient/{patient_id}",
        bonus_history="/api/loyalty/bonus/patient/{patient_id}/history"),
    section("quality", "HMS", "Quality assessment and feedback", "quality_view",
        assessments="/api/service-quality/analyses", assessment="/api/service-quality/analyses/{analysis_id}",
        dashboard="/api/service-quality/dashboard/stats", feedback="/api/feedback"),
    section("staff", "Management", "Employees and permissions", "staff_view",
        staff="/api/staff/", employee="/api/staff/{staff_id}", permissions="/api/staff/{staff_id}/permissions"),
    section("settings", "Management", "Safe clinic settings and notification rules", "system_settings",
        notification_rules="/api/notification-rules", consent_readiness="/api/patient-terms/readiness"),
    section("finance", "Finance", "Financial summary and owner-visible payment operations", "finance_view statistics_view",
        summary="/api/reports/services-report", filters="/api/reports/services-report/filters",
        operations="/api/reports/services-report/operations"),
    section("finance_cash", "Finance", "Clinic-wide recorded cash operations by date, method and employee (explicit grant)", "finance_view statistics_view",
        operations="/api/reports/services-report/operations"),
    section("payroll", "Finance", "Payroll", "payroll_view", doctor_payroll="/api/doctors/salary-report"),
    section("doctor_rates", "Finance", "Doctor compensation rates", "doctors_view payroll_view",
        doctors="/api/doctors", doctor="/api/doctors/{doctor_id}"),
    Section("doctor_rates_edit", "Finance", "Update doctor compensation rates",
        ("doctors_view", "doctors_edit", "payroll_view"), MappingProxyType({}), True,
        Mutation("update_doctor_rate", "edit", DOCTOR_RATE_TARGETS, confirm_required=True)),
    section("admin_bonuses", "Finance", "Administrator bonuses", "admin_bonus_view patients_view",
        bonuses="/api/admin-bonuses", settings="/api/admin-bonuses/settings"),
    section("crm_leads", "CRM", "Leads and sales pipeline", "crm_view",
        leads="/api/crm/leads/", lead="/api/crm/leads/{lead_id}", kanban="/api/crm/leads/kanban",
        columns="/api/crm/kanban/columns", statistics="/api/crm/leads/statistics/summary"),
    section("crm_contacts", "CRM", "Contacts and clients", "crm_view",
        contacts="/api/crm/contacts", contact="/api/crm/contacts/{contact_id}",
        clients="/api/crm/clients/", client="/api/crm/clients/{client_id}"),
    section("crm_deals", "CRM", "Deals", "crm_view",
        deals="/api/crm/deals/", deal="/api/crm/deals/{deal_id}", statistics="/api/crm/deals/statistics/summary"),
    section("crm_tasks", "CRM", "Tasks, summary and overdue tasks", "crm_tasks_view",
        tasks="/api/crm/tasks", task="/api/crm/tasks/{task_id}", summary="/api/crm/tasks/summary",
        today="/api/crm/tasks/today", overdue="/api/crm/tasks/overdue"),
    section("crm_analytics", "CRM", "Sales funnel analytics", "crm_view",
        funnel="/api/crm/funnel/report", funnel_options="/api/crm/funnel/options",
        lead_statistics="/api/crm/leads/statistics/summary", client_statistics="/api/crm/clients/statistics/summary",
        deal_statistics="/api/crm/deals/statistics/summary"),
    section("crm_sources", "CRM", "Lead sources and channels", "crm_view",
        sources="/api/crm/sources/", source="/api/crm/sources/{source_id}",
        statistics="/api/crm/sources/statistics/summary", configuration="/api/crm/sources/configuration/catalog"),
    section("telephony", "CRM", "Call records", "crm_view",
        calls="/api/telephony/calls", phone_calls="/api/telephony/calls/{phone}"),
    section("warehouse", "Warehouse", "Warehouse stock, lots, movements and inventories", "warehouse_view",
        stock="/api/warehouse/state", materials="/api/materials", needs_attention="/api/materials/needs-attention",
        inventories="/api/inventories", inventory="/api/inventories/{inventory_id}"),
    section("broadcast", "WhatsApp", "Broadcast templates and channels (read only)", "crm_view broadcast_view",
        templates="/api/wazzup/templates", channels="/api/wazzup/channels"),
    section("whatsapp", "WhatsApp", "Existing CRM WhatsApp chats and message history", "crm_view",
        chats="/api/wazzup/chats", chat="/api/wazzup/chats/{phone}", history="/api/wazzup/messages/history/{phone}"),
    Section("whatsapp_reply", "WhatsApp", "Reply to existing customer messages", ("crm_view", "crm_edit"), MappingProxyType({}), True),
)
BY_KEY = MappingProxyType({item.key: item for item in SECTIONS})
PORTAL_TOOLS = MappingProxyType({item.tool_name: item for item in SECTIONS})
