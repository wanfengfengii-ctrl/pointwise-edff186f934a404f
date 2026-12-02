from dataclasses import dataclass
import json

from monitor.admission import active_commitments, eligible_recovery_blocks, make_plan
from monitor.cutoff import is_before_cutoff
from monitor.recovery import get_order, list_orders, recovery_view
from monitor.sessions import get_session
from playout.effects import list_effects
from playout.position import get_position
from playout.requests import get_advance_request
from playout.snapshots import get_snapshot
from radio_http import BusinessError, fields, pack, text


@dataclass(frozen=True)
class CreditCorrection:
    correction_id: str
    session_id: str
    request_id: str
    recovery_id: str
    original_recovery_id: str
    block: int
    result: str


def initialize_corrections(db):
    db.execute('''CREATE TABLE IF NOT EXISTS credit_corrections (
        correction_id TEXT PRIMARY KEY, session_id TEXT NOT NULL, request_id TEXT NOT NULL UNIQUE,
        recovery_id TEXT NOT NULL, original_recovery_id TEXT NOT NULL, block INTEGER NOT NULL,
        result TEXT NOT NULL
    )''')
    db.execute('CREATE INDEX IF NOT EXISTS correction_session ON credit_corrections (session_id)')


def record_correction(db, correction):
    db.execute('INSERT INTO credit_corrections VALUES (?, ?, ?, ?, ?, ?, ?)', (
        correction.correction_id, correction.session_id, correction.request_id,
        correction.recovery_id, correction.original_recovery_id, correction.block, correction.result,
    ))


def unpack_correction(row):
    return CreditCorrection(**dict(row))


def get_correction(db, correction_id):
    row = db.execute('SELECT * FROM credit_corrections WHERE correction_id = ?', (correction_id,)).fetchone()
    return unpack_correction(row) if row else None


def list_corrections(db, session_id):
    rows = db.execute('SELECT * FROM credit_corrections WHERE session_id = ? ORDER BY rowid', (session_id,))
    return [unpack_correction(row) for row in rows]


def correction_attribution(db, session_id):
    """Map an original advance request id to its effective recovery id."""
    return {
        correction.request_id: correction.recovery_id
        for correction in list_corrections(db, session_id)
    }


def correction_wire(correction):
    return {
        'status': 'corrected',
        'correction_id': correction.correction_id,
        'session_id': correction.session_id,
        'request_id': correction.request_id,
        'block': correction.block,
        'original_recovery_id': correction.original_recovery_id,
        'effective_recovery_id': correction.recovery_id,
    }


def list_correction_wire(db, session_id):
    return [correction_wire(item) for item in list_corrections(db, session_id)]


def _correction_feasible(db, session_id, effects, attribution):
    """After moving one skip credit, every remaining debt must still be schedulable."""
    snapshot = get_snapshot(db, session_id)
    orders = list_orders(db, session_id)
    active = active_commitments(orders, effects, attribution)
    current = get_position(db, session_id).next_block
    cutoff = max((row[1] for row in active), default=current)
    candidates = eligible_recovery_blocks(db, snapshot, current, cutoff)
    return make_plan(active, candidates) is not None


def _required_text(value, name, reason):
    try:
        return text(value[name], reason)
    except BusinessError as error:
        raise BusinessError(error.reason, 400) from error


def apply_correction(db, value):
    fields(value, ('correction_id', 'session_id', 'request_id', 'recovery_id'))
    correction_id = _required_text(value, 'correction_id', 'invalid_correction_id')
    session_id = _required_text(value, 'session_id', 'invalid_session_id')
    request_id = _required_text(value, 'request_id', 'invalid_advance_id')
    target_id = _required_text(value, 'recovery_id', 'invalid_recovery_id')

    existing = get_correction(db, correction_id)
    if existing is not None:
        if (existing.session_id, existing.request_id, existing.recovery_id) != (
            session_id, request_id, target_id,
        ):
            raise BusinessError('correction_parameters_changed', 409)
        return json.loads(existing.result)

    session = get_session(db, session_id)
    if session is None:
        raise BusinessError('session_unknown', 404)
    if not session.credit_correction:
        raise BusinessError('credit_correction_disabled', 409)
    if list_corrections(db, session_id):
        raise BusinessError('correction_already_completed', 409)

    advance = get_advance_request(db, request_id)
    if advance is None:
        raise BusinessError('advance_unknown', 404)
    parameters, outcome = advance
    if parameters.get('session_id') != session_id or not isinstance(outcome, dict):
        raise BusinessError('correction_request_not_skip', 409)
    effect = outcome.get('effect')
    if (outcome.get('status') != 'advanced' or not isinstance(effect, dict)
            or effect.get('kind') != 'skipped' or effect.get('reason') != 'delay_recovery'
            or effect.get('request_id') != request_id or effect.get('session_id') != session_id):
        raise BusinessError('correction_request_not_skip', 409)

    block = effect['block']
    original_id = effect.get('recovery_id')
    if not isinstance(original_id, str) or not original_id:
        raise BusinessError('correction_request_not_skip', 409)
    if target_id == original_id:
        raise BusinessError('correction_attribution_unchanged', 409)

    original_order = get_order(db, original_id)
    target_order = get_order(db, target_id)
    if original_order is None or original_order.session_id != session_id:
        raise BusinessError('recovery_unknown', 404)
    if target_order is None or target_order.session_id != session_id:
        raise BusinessError('recovery_unknown', 404)

    effects = list_effects(db, session_id)
    attribution = correction_attribution(db, session_id)
    original_view = recovery_view(original_order, effects, attribution)
    target_view = recovery_view(target_order, effects, attribution)
    if original_view['status'] != 'completed':
        raise BusinessError('original_recovery_unsettled', 409)
    if target_order.rejection is not None or target_view['actual'] >= target_order.quantity:
        raise BusinessError('target_recovery_not_outstanding', 409)
    if not is_before_cutoff(block, target_order.cutoff_block):
        raise BusinessError('correction_after_target_cutoff', 409)

    new_attribution = {**attribution, request_id: target_id}
    if not _correction_feasible(db, session_id, effects, new_attribution):
        raise BusinessError('correction_no_feasible_plan', 409)

    result = {
        'status': 'corrected',
        'correction_id': correction_id,
        'session_id': session_id,
        'request_id': request_id,
        'original_recovery_id': original_id,
        'effective_recovery_id': target_id,
    }
    record_correction(db, CreditCorrection(
        correction_id=correction_id, session_id=session_id, request_id=request_id,
        recovery_id=target_id, original_recovery_id=original_id, block=block,
        result=pack(result),
    ))
    return result
