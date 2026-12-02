import json

from editorial.dispatch import post_recovery_correction
from handover.readback import report_references_orders
from radio_http import BusinessError, TransportUnavailable, fields, pack, text, transaction


CORRECTION_FIELDS = ('correction_id', 'session_id', 'request_id', 'recovery_id')


def initialize_corrections(db):
    db.execute('''CREATE TABLE IF NOT EXISTS recovery_corrections (
        correction_id TEXT PRIMARY KEY, request TEXT NOT NULL, outcome TEXT
    )''')


def parse_correction(value):
    fields(value, CORRECTION_FIELDS)
    params = {}
    for name in CORRECTION_FIELDS:
        try:
            params[name] = text(value[name], f'invalid_{name}')
        except BusinessError as error:
            raise BusinessError(error.reason, 400) from error
    return params


def pending_payload(correction_id, session_id, reason='correction_pending'):
    return 202, {
        'status': 'pending', 'correction_id': correction_id, 'session_id': session_id,
        'reason': reason, 'receipt': None,
    }


def bind_correction(db, params):
    row = db.execute(
        'SELECT request, outcome FROM recovery_corrections WHERE correction_id = ?',
        (params['correction_id'],),
    ).fetchone()
    if row is None:
        db.execute('INSERT INTO recovery_corrections VALUES (?, ?, NULL)',
                   (params['correction_id'], pack(params)))
        return None, None
    stored_request = json.loads(row['request'])
    if stored_request != params:
        raise BusinessError('correction_parameters_changed', 409)
    outcome = json.loads(row['outcome']) if row['outcome'] else None
    return stored_request, outcome


def store_outcome(db, correction_id, outcome):
    db.execute('UPDATE recovery_corrections SET outcome = ? WHERE correction_id = ?',
               (pack(outcome), correction_id))


def terminal_rejection(path, correction_id, reason, code):
    with transaction(path, write=True) as db:
        store_outcome(db, correction_id, {'status': 'rejected', 'code': code, 'reason': reason})
    raise BusinessError(reason, code)


def read_correction_verdict(db, correction_id):
    row = db.execute(
        'SELECT outcome FROM recovery_corrections WHERE correction_id = ?', (correction_id,),
    ).fetchone()
    if row is None:
        raise BusinessError('correction_unknown', 404)
    outcome = json.loads(row['outcome']) if row['outcome'] else None
    if outcome is None:
        return 202, {
            'status': 'pending', 'correction_id': correction_id,
            'reason': 'correction_pending', 'receipt': None,
        }
    if outcome.get('status') == 'corrected':
        return 200, outcome
    raise BusinessError(outcome.get('reason', 'correction_rejected'), outcome.get('code', 409))


def correction_freshness_gate(path, session_id, evidence):
    """Reject signing from evidence taken before a desk-known correction settled.

    Returns an HTTP (code, payload) pending tuple when the evidence does not yet
    reflect a correction the production end knows about, otherwise None.
    """
    evidence_ids = {
        correction.get('correction_id')
        for correction in evidence.get('corrections') or []
        if isinstance(correction, dict)
    }
    with transaction(path) as db:
        rows = db.execute('SELECT correction_id, request, outcome FROM recovery_corrections').fetchall()
    for row in rows:
        params = json.loads(row['request'])
        if params.get('session_id') != session_id:
            continue
        correction_id = row['correction_id']
        if correction_id in evidence_ids:
            continue
        outcome = json.loads(row['outcome']) if row['outcome'] else None
        if outcome is None or outcome.get('status') == 'corrected':
            return pending_payload(correction_id, session_id, 'correction_state_pending')
    return None


def submit_correction(path, peer, fetch_evidence, value):
    params = parse_correction(value)
    correction_id = params['correction_id']
    session_id = params['session_id']
    request_id = params['request_id']
    target_id = params['recovery_id']

    with transaction(path, write=True) as db:
        _, outcome = bind_correction(db, params)
    if outcome is not None:
        if outcome.get('status') == 'corrected':
            return 200, outcome
        if outcome.get('status') == 'rejected':
            raise BusinessError(outcome.get('reason', 'correction_rejected'), outcome.get('code', 409))

    try:
        evidence = fetch_evidence(session_id)
    except TransportUnavailable:
        return pending_payload(correction_id, session_id, 'evidence_unavailable')
    if evidence.get('session', {}).get('session_id') != session_id:
        raise BusinessError('evidence_identity_mismatch')

    corrections = evidence.get('corrections') or []
    already_effective = any(
        correction.get('correction_id') == correction_id for correction in corrections
        if isinstance(correction, dict)
    )

    if not evidence.get('session', {}).get('credit_correction', False):
        return terminal_rejection(path, correction_id, 'credit_correction_disabled', 409)

    effect = next(
        (item for item in evidence.get('effects', []) if item.get('request_id') == request_id),
        None,
    )
    if effect is None:
        return terminal_rejection(path, correction_id, 'advance_unknown', 404)
    if effect.get('kind') != 'skipped':
        return terminal_rejection(path, correction_id, 'correction_request_not_skip', 409)
    original_id = effect.get('recovery_id')

    if not already_effective:
        with transaction(path) as db:
            locked_by = report_references_orders(db, session_id, {original_id, target_id})
        if locked_by is not None:
            return terminal_rejection(path, correction_id, 'correction_locked_by_handover', 409)

    observation = post_recovery_correction(peer, params)
    if observation is None:
        return pending_payload(correction_id, session_id, 'correction_unresolved')
    code, body = observation
    if code == 200 and isinstance(body, dict) and body.get('status') == 'corrected':
        with transaction(path, write=True) as db:
            store_outcome(db, correction_id, body)
        return 200, body
    if code in (400, 404, 409) and isinstance(body, dict):
        return terminal_rejection(path, correction_id, body.get('reason', 'correction_rejected'), code)
    return pending_payload(correction_id, session_id, 'peer_unavailable')
