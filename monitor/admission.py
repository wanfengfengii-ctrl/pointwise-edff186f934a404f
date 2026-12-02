from dataclasses import replace

from monitor.cutoff import is_before_cutoff, resolve_cutoff
from monitor.recovery import (
    RecoveryOrder, count_recovered_blocks, get_order, list_orders, lookup_recovery, record_recovery_order,
)
from monitor.sessions import require_session
from playout.effects import list_effects
from playout.output import occupied_blocks
from playout.snapshots import get_snapshot
from programme.silence import is_declared_silence
from radio_http import BusinessError, fields, integer, text


def eligible_recovery_blocks(db, snapshot, start, cutoff, exclude=()):
    edition = snapshot.edition
    unavailable = occupied_blocks(db, snapshot.session_id, start) | set(exclude)
    return [block.block for block in edition.blocks[start - 1:cutoff - 1] if (
        is_declared_silence(block, edition.silence) and block.block not in unavailable
    )]


def make_plan(orders, candidates):
    slots = iter(sorted(candidates))
    plan = {}
    for key, cutoff, remaining in sorted(orders, key=lambda row: (row[1], row[0])):
        for _ in range(remaining):
            block = next(slots, None)
            if block is None or block >= cutoff:
                return None
            plan[block] = key
    return plan


def active_commitments(orders, effects, attribution=None):
    active = []
    for order in orders:
        if order.rejection is None:
            remaining = order.quantity - count_recovered_blocks(order, effects, attribution)
            if remaining > 0:
                active.append((order.recovery_id, order.cutoff_block, remaining))
    return active


def plan_inputs(db, snapshot, start, *, exclude=()):
    orders = list_orders(db, snapshot.session_id)
    effects = list_effects(db, snapshot.session_id)
    from monitor.correction import correction_attribution
    attribution = correction_attribution(db, snapshot.session_id)
    active = active_commitments(orders, effects, attribution)
    cutoff = max((row[1] for row in active), default=start)
    return active, eligible_recovery_blocks(db, snapshot, start, cutoff, exclude)


def preserves_commitments(db, snapshot, start, target):
    active, candidates = plan_inputs(db, snapshot, start, exclude=(target,))
    return make_plan(active, candidates) is not None


def choose_plan(active, candidates, current, hint):
    plan = make_plan(active, candidates)
    if plan is None or current not in plan or hint is None or hint['block'] != current:
        return plan
    proposed = hint['recovery_id']
    for key, cutoff, _ in active:
        if key != proposed or not is_before_cutoff(current, cutoff):
            continue
        remaining = [(name, end, count - (name == proposed)) for name, end, count in active]
        later = make_plan(remaining, (block for block in candidates if block > current))
        if later is not None:
            later[current] = proposed
            return later
    return plan


def admit_recovery(db, value, next_block):
    fields(value, ('session_id', 'recovery_id', 'quantity', 'cutoff'))
    sid = text(value['session_id'], 'invalid_session_id')
    rid = text(value['recovery_id'], 'invalid_recovery_id')
    quantity = integer(value['quantity'], 'invalid_recovery_quantity')
    marker = text(value['cutoff'], 'invalid_cutoff')
    existing = get_order(db, rid)
    if existing is not None:
        if (sid, quantity, marker) != (existing.session_id, existing.quantity, existing.cutoff):
            raise BusinessError('recovery_parameters_changed', 409)
        return lookup_recovery(db, sid, rid)
    session = require_session(db, sid)
    snapshot = get_snapshot(db, sid)
    try:
        cutoff = resolve_cutoff(snapshot, marker)
    except BusinessError:
        cutoff = None
    order = RecoveryOrder(rid, sid, quantity, marker, cutoff)
    if not is_before_cutoff(next_block, cutoff):
        order = replace(order, rejection='invalid_cutoff')
    else:
        orders = list_orders(db, sid)
        committed = sum(item.quantity for item in orders if item.rejection is None)
        if committed + quantity > session.initial_delay:
            order = replace(order, rejection='insufficient_delay')
        else:
            from monitor.correction import correction_attribution
            attribution = correction_attribution(db, sid)
            active = active_commitments(orders, list_effects(db, sid), attribution) + [(rid, cutoff, quantity)]
            candidates = eligible_recovery_blocks(db, snapshot, next_block, max(row[1] for row in active))
            plan = make_plan(active, candidates)
            if plan is None:
                order = replace(order, rejection='insufficient_silence')
            else:
                order = replace(order, initial_blocks=tuple(block for block, key in plan.items() if key == rid))
    record_recovery_order(db, order)
    return lookup_recovery(db, sid, rid)
