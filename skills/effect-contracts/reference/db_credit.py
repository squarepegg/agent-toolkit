"""Worked contract: credit a customer (UPDATE customers + INSERT credit_ledger) in SQLite.

Illustrative; needs the `agent-effects` package. Implementations to run the SAME contract over
(the fault matrix): correct; update without WHERE; never committed; two autocommit statements with the
second failure swallowed; off-by-one customer id; correct but the connection drops after commit;
correct but the connection drops before commit.
"""
from agent_effects import APPLIED, NOT_APPLIED, EffectClass


def snapshot(db):
    """JSON-friendly: string keys, lists. Read with a FRESH connection, not the tool's."""
    c = db.connect()
    try:
        credits = {str(i): v for i, v in c.execute("SELECT id, credit FROM customers")}
        ledger = [list(r) for r in c.execute(
            "SELECT request_id, customer_id, amount FROM credit_ledger ORDER BY rowid")]
    finally:
        c.close()
    return {"credits": credits, "ledger": ledger}


def verify_credit(a, result, db, before):
    now = snapshot(db)
    want = dict(before["credits"])
    want[str(a.customer_id)] += a.amount
    # Compare every id seen before or after, so changed, added and deleted rows are all named.
    problems = [f"customer {cid}: credit {now['credits'].get(cid)}, expected {want.get(cid)}"
                for cid in sorted(want.keys() | now["credits"].keys())
                if now["credits"].get(cid) != want.get(cid)]
    rows = [r for r in now["ledger"] if r[0] == a.request_id]
    if rows != [[a.request_id, a.customer_id, a.amount]]:                     # exactly once
        problems.append(f"ledger rows for request: {rows}")
    assert not problems, "; ".join(problems)


def reconcile_credit(a, db, before):
    now = snapshot(db)
    if any(r[0] == a.request_id for r in now["ledger"]):
        return APPLIED
    if now == before:
        return NOT_APPLIED
    return "unknown"  # credit moved but no ledger row: a human decides


def guard(rt, db, impl):
    @rt.effect(
        cls=EffectClass.IRREVERSIBLE,
        idempotency_key=lambda a: f"credit:{a.request_id}",
        before=lambda a, db: snapshot(db),
        verify=verify_credit,
        reconcile=reconcile_credit,
    )
    def apply_credit(customer_id: int, amount: int, request_id: str):
        return impl(db, customer_id, amount, request_id)

    return apply_credit
