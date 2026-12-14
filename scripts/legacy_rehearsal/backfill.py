"""Disposable rehearsal only. Never connects to runtime databases or controls writers."""

from sqlalchemy import MetaData, Table, create_engine, select, text

TABLES = {
    "identity": ("users",),
    "events": ("events",),
    "ticketing": ("zones", "seats", "orders", "order_items", "tickets"),
}


def copy_missing(source, target, names):
    """Insert missing rows and reject any differing existing row, atomically per target."""
    with source.connect() as src, target.begin() as dst:
        if src.dialect.name == "postgresql":
            src.execute(
                text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            )
        for name in names:
            s = Table(name, MetaData(), autoload_with=src)
            t = Table(name, MetaData(), autoload_with=dst)
            if set(s.columns.keys()) - set(t.columns.keys()):
                raise ValueError(f"{name}: target lacks source columns")
            columns = [c.name for c in s.columns if c.name in t.columns]
            keys = [c.name for c in s.primary_key.columns]
            if not keys or not set(keys).issubset(columns):
                raise ValueError(f"{name}: no compatible primary key")
            source_rows = [
                dict(r)
                for r in src.execute(select(*(s.c[c] for c in columns))).mappings()
            ]
            target_rows = [
                dict(r)
                for r in dst.execute(select(*(t.c[c] for c in columns))).mappings()
            ]
            existing = {tuple(row[k] for k in keys): row for row in target_rows}
            incoming = {tuple(row[k] for k in keys): row for row in source_rows}
            if set(existing) - set(incoming):
                raise ValueError(f"{name}: extra target records")
            for key, row in incoming.items():
                if key in existing and existing[key] != row:
                    raise ValueError(f"{name}: conflicting target record")
                if key not in existing:
                    dst.execute(t.insert().values(**row))


def prepare_gates(events, ticketing):
    """Create matching initial gates after event and inventory snapshots."""
    with events.connect() as src, ticketing.begin() as dst:
        rows = src.execute(
            text("SELECT id, status, revision FROM events ORDER BY id")
        ).all()
        gates = {
            r.event_id: r
            for r in dst.execute(
                text("SELECT event_id, state, version, event_revision FROM sale_gates")
            )
        }
        if set(gates) - {r.id for r in rows}:
            raise ValueError("extra gates")
        for row in rows:
            state = {"published": "open", "draft": "closed"}.get(row.status)
            if state is None:
                raise ValueError("unsupported event status")
            current = gates.get(row.id)
            if current and (current.state, current.version, current.event_revision) != (
                state,
                0,
                row.revision,
            ):
                raise ValueError("conflicting gate")
            if current is None:
                dst.execute(
                    text(
                        "INSERT INTO sale_gates (event_id, state, version, event_revision) VALUES (:id, :state, 0, :revision)"
                    ),
                    {"id": row.id, "state": state, "revision": row.revision},
                )


def engines(urls):
    return {name: create_engine(url, pool_pre_ping=True) for name, url in urls.items()}


def reconcile_purchases(ticketing, legacy):
    """Replay confirmed new-system purchases into a frozen disposable Legacy copy.

    Reject non-purchase changes and unexpected inventory deltas. Does not freeze writers.
    """
    with ticketing.connect() as src, legacy.begin() as dst:
        if src.dialect.name == "postgresql":
            src.execute(
                text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            )
        names = ("zones", "seats", "orders", "order_items", "tickets")
        pairs = {
            name: (
                Table(name, MetaData(), autoload_with=src),
                Table(name, MetaData(), autoload_with=dst),
            )
            for name in names
        }
        rows = {}
        for name, (s, d) in pairs.items():
            cols = [c.name for c in d.columns if c.name in s.columns]
            keys = [c.name for c in d.primary_key.columns]

            def read(connection, table, keys=keys, cols=cols):
                return {
                    tuple(row[k] for k in keys): dict(row)
                    for row in connection.execute(
                        select(*(table.c[c] for c in cols))
                    ).mappings()
                }

            rows[name] = (read(src, s), read(dst, d))
        for name in ("seats", "orders", "order_items", "tickets"):
            newer, older = rows[name]
            if set(older) - set(newer) or any(
                newer[key] != value for key, value in older.items()
            ):
                raise ValueError(f"{name}: Legacy row missing or changed")
        target_zones, legacy_zones = rows["zones"]
        if set(target_zones) != set(legacy_zones):
            raise ValueError("zones changed after cutover")
        new_orders = set(rows["orders"][0]) - set(rows["orders"][1])
        new_items = {
            key: value
            for key, value in rows["order_items"][0].items()
            if key not in rows["order_items"][1]
        }
        new_tickets = {
            key: value
            for key, value in rows["tickets"][0].items()
            if key not in rows["tickets"][1]
        }
        if any((row["order_id"],) not in new_orders for row in new_items.values()):
            raise ValueError("new item refers to preexisting order")
        if any(
            (row["order_item_id"],) not in new_items for row in new_tickets.values()
        ):
            raise ValueError("new ticket refers to preexisting item")
        for key in new_orders:
            order = rows["orders"][0][key]
            items = [item for item in new_items.values() if item["order_id"] == key[0]]
            if (
                not items
                or sum(item["subtotal_minor"] for item in items) != order["total_minor"]
            ):
                raise ValueError("order items or total mismatch")
            if any((item["zone_id"],) not in legacy_zones for item in items):
                raise ValueError("order references unknown zone")
            if any(
                legacy_zones[(item["zone_id"],)]["event_id"] != order["event_id"]
                or legacy_zones[(item["zone_id"],)]["currency"] != order["currency"]
                for item in items
            ):
                raise ValueError("order event or currency mismatch")
        for key, item in new_items.items():
            tickets = [
                row for row in new_tickets.values() if row["order_item_id"] == key[0]
            ]
            if len(tickets) != item["quantity"] or any(
                row["zone_id"] != item["zone_id"] for row in tickets
            ):
                raise ValueError("ticket quantity or zone mismatch")
            mode = legacy_zones[(item["zone_id"],)]["mode"]
            if any((row["seat_id"] is None) != (mode == "general") for row in tickets):
                raise ValueError("ticket seat does not match zone mode")
        for key, old in legacy_zones.items():
            new = target_zones[key]
            if any(old[c] != new[c] for c in old if c != "available"):
                raise ValueError("zone configuration changed")
            sold = sum(
                item["quantity"]
                for item in new_items.values()
                if item["zone_id"] == key[0]
            )
            if old["mode"] == "general" and old["available"] - new["available"] != sold:
                raise ValueError("stock delta does not match purchases")
            if old["mode"] == "numbered" and old["available"] != new["available"]:
                raise ValueError("numbered zone stock changed")
        for name in ("orders", "order_items", "tickets"):
            newer, older = rows[name]
            for key in newer.keys() - older.keys():
                dst.execute(pairs[name][1].insert().values(**newer[key]))
        zones = pairs["zones"][1]
        for key, newer in target_zones.items():
            if newer["available"] != legacy_zones[key]["available"]:
                dst.execute(
                    zones.update()
                    .where(zones.c.id == key[0])
                    .values(available=newer["available"])
                )
