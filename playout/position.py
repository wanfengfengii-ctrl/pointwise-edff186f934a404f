from dataclasses import dataclass

from monitor.admission import choose_plan, plan_inputs
from monitor.recovery import get_order
from playout.effects import record_effect
from playout.output import build_output_effect, get_playout_draft
from playout.requests import bind_advance_request, record_advance_receipt
from playout.skip import build_skip_effect, validate_skip_action
from playout.snapshots import get_snapshot
from radio_http import BusinessError


@dataclass(frozen=True)
class Cursor:
    session_id: str
    next_block: int


def initialize_positions(db):
    db.execute('CREATE TABLE IF NOT EXISTS positions (session_id TEXT PRIMARY KEY, next_block INTEGER NOT NULL)')


def start_position(db, session_id):
    db.execute('INSERT OR IGNORE INTO positions VALUES (?, 1)', (session_id,))


def get_position(db, session_id):
    row = db.execute('SELECT next_block FROM positions WHERE session_id = ?', (session_id,)).fetchone()
    if row is None:
        raise BusinessError('session_unknown', 404)
    return Cursor(session_id, row['next_block'])


def advance(db, request):
    previous = bind_advance_request(db, request)
    if previous is not None:
        return previous
    sid = request.session_id
    current = get_position(db, sid).next_block
    snapshot = get_snapshot(db, sid)
    base = {'request_id': request.request_id, 'effect': None, 'receipt': None}
    if request.expected_block is not None and current != request.expected_block:
        result = dict(base, status='rejected', reason='position_changed', next_block=current)
    elif current > len(snapshot.edition.blocks):
        result = dict(base, status='ended', next_block=current)
    else:
        active, candidates = plan_inputs(db, snapshot, current)
        plan = choose_plan(active, candidates, current, request.skip_hint)
        if plan is None:
            return dict(base, status='pending', reason='recovery_unresolved', next_block=current)
        block = snapshot.edition.blocks[current - 1]
        draft = get_playout_draft(db, sid, current)
        key = plan.get(current)
        order = get_order(db, key) if key is not None else None
        remaining = next((count for rid, _, count in active if rid == key), 0)
        if order is not None:
            if not validate_skip_action(block, snapshot.edition.silence, draft, order, remaining):
                return dict(base, status='pending', reason='skip_unresolved', next_block=current)
            effect = build_skip_effect(sid, request.request_id, block, order)
        else:
            effect = build_output_effect(sid, request.request_id, block, draft)
        record_effect(db, effect)
        db.execute('UPDATE positions SET next_block = ? WHERE session_id = ?', (current + 1, sid))
        result = dict(base, status='advanced', effect=effect.to_wire(), next_block=current + 1,
                      receipt=f'advance:{request.request_id}')
    record_advance_receipt(db, request, result)
    return result
