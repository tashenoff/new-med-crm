# Warehouse 2.0 MCP (Marketplace connection)

The existing Streamable HTTP endpoint and marketplace connection key are used.
No new rights are granted to existing connections automatically.

## Grants and tool discovery
- Marketplace read: `read_marketplace({})` is available when disconnected,
  paused, preparing or active. Requires explicit system settings and warehouse read permission.
- Marketplace transition: `change_warehouse_module` requires the Marketplace read
  grant and system settings, warehouse view/edit. It affects only the warehouse module.
- Warehouse read: `read_warehouse` has the existing state/material resources and
  bounded reference, positions, journal resources. Use journal with kind=inventory
  for current physical counts; inventories/inventory refer to older documents.
- Material create/update/archive/restore, physical operations, configuration and
  reversal have separate write grants. Every warehouse write grant also requires
  warehouse read. Configuration needs system settings, and archival/reversal need
  warehouse delete. A grant never changes staff permissions.
- Stock tools are unavailable when legacy/paused; compatible preparation tools are
  available during preparation when the Marketplace read scope is also explicitly selected. Preparation allows only opening/count setup,
  locations, suppliers, units and material catalog changes, not receipts or ordinary
  inventories. Refresh the client's tools/list after switching mode or modifying a grant.
- OAuth finance-only grants are unchanged. A key cannot alter its own grants.

## Workflow examples (synthetic IDs only)
1. Read Marketplace. Use the returned revision and mode; if paused, ask the user
   for confirmation to resume. If legacy is empty, connect_empty; otherwise prepare,
   reconcile actual quantities and activate with reconciled=true. Every transition
   requires confirmed=true and a fresh UUID operation_id. Never infer reconciliation.
2. Read warehouse resource=reference for IDs and allowed writeoff reasons.
   Read resource=positions with location_id/material_id for quantities and lots.
3. Post record_warehouse_operation, confirmed=true and a UUID operation_id, command:
   {"kind":"inventory","location_id":"main","lines":[{"material_id":"EXAMPLE","expected_quantity":"10","quantity":"7"}]}
   The expected quantity is the observed balance, not the actual count; a positive
   difference requires an explicit purchase_price per base unit. Never guess the count.
4. Read resource=journal with kind=inventory; use next_before_id as before_id for
   further pages. Filter by location_id, material_id, supplier_id, date_from, date_to.
5. Receipts, transfers, non-clinical writeoffs, opening counts and configuration are
   recorded in the existing journal; reversal creates a new event, never deletes the
   original. Clinical consumption remains a separate HMS workflow. No direct balance mutation.

Every confirmed write has an operation UUID and audit state; retry with the same
arguments and UUID, not a new one. A completed retry returns duplicate=true.
WAREHOUSE_CONFLICT_RECHECK means re-read state and reconcile;
WAREHOUSE_OUTCOME_UNKNOWN means check the journal/status before any new attempt.
Do not treat a pending/unknown result as a failed write.
