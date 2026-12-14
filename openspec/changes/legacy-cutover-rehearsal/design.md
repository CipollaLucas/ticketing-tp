## Approach

Use the existing abort guard and restore checks as inputs. Distinguish rehearsal entry, pre-write abort, post-write reconciliation and the subsequent team decision. Record specific data invariants for each store and stop on unknown results.

The minimal disposable prototype copies stable Legacy row identifiers and business fields to Identity, Events and Ticketing, with a closed or open sales gate derived from each event's status. Sessions are deliberately invalidated and users reauthenticate. Targets must be empty or already exactly match. Each target transaction is independently restartable; mismatches stop the run. A post-cutover return requires both writers frozen and reconciles target purchase rows and stock into the Legacy copy, preserving order, ticket, seat and idempotency fields. This prototype is limited to synthetic disposable databases; source freeze and operational authorization are outside its automation and must be demonstrated separately.
