## Context

The owner endpoint verifies draft ownership in Events before writing Ticketing inventory. Publication and zone creation must serialize on the same gate.

## Decisions

Use a framework-free configure_zone function to build and validate the inventory and assign IDs once. Pass the zone and seats to a single atomic persistence operation. The SQLAlchemy adapter provisions the gate on conflict, selects it for update, rejects open gates and commits the inventory together. The endpoint translates adapter outcomes into the existing HTTP responses.

Extend the static boundary lists and exercise the reviewer’s two import mutations. Reuse the live PostgreSQL lock test through the new application entry point.

## Risks

Splitting the gate check and write into separate transactions could allow inventory changes after opening sales. Keep both operations in one session transaction and verify observable contention on PostgreSQL.
