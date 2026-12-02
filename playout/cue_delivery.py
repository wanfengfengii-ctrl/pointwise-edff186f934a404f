import json

from editorial.placement import CueTarget, parse_cue_payload, validate_cue_target
from monitor.admission import preserves_commitments
from monitor.sessions import get_session
from playout.effects import get_effect
from playout.output import PlayoutDraft, get_playout_draft, store_playout_draft
from playout.position import get_position
from playout.snapshots import get_snapshot
from radio_http import BusinessError, pack


def initialize_cue_deliveries(db):
    db.execute('CREATE TABLE IF NOT EXISTS cue_deliveries (cue_id TEXT PRIMARY KEY, evidence TEXT NOT NULL)')


def read_cue_evidence(db, cue_id):
    row = db.execute('SELECT evidence FROM cue_deliveries WHERE cue_id = ?', (cue_id,)).fetchone()
    return json.loads(row['evidence']) if row is not None else None


def decide_target(db, request, snapshot):
    target = CueTarget(request['session_id'], request['block'])
    if not validate_cue_target(target, snapshot.edition):
        return 'target_unknown'
    effect = get_effect(db, target.session_id, target.block)
    if effect is not None:
        return 'target_skipped' if effect.kind == 'skipped' else 'target_output'
    next_block = get_position(db, target.session_id).next_block
    if target.block < next_block:
        raise RuntimeError('playout cursor advanced without a block effect')
    if get_playout_draft(db, target.session_id, target.block) is not None:
        return 'target_occupied'
    if not preserves_commitments(db, snapshot, next_block, target.block):
        return 'recovery_would_fail'
    return None


def accept_cue_for_playout(db, value):
    request = parse_cue_payload(value)
    cue_id = request['cue_id']
    existing = read_cue_evidence(db, cue_id)
    if existing is not None:
        if existing['request'] != request:
            raise BusinessError('cue_parameters_changed', 409)
        return existing
    session = get_session(db, request['session_id'])
    if session is None:
        edition_id = None
        reason = 'session_unknown'
    else:
        snapshot = get_snapshot(db, session.session_id)
        edition_id = snapshot.edition.edition_id
        reason = decide_target(db, request, snapshot)
        if reason is None:
            store_playout_draft(db, PlayoutDraft(edition_id=edition_id, **request))
    evidence = {
        'request': request, 'edition_id': edition_id,
        'status': 'confirmed' if reason is None else 'rejected', 'reason': reason,
    }
    db.execute('INSERT INTO cue_deliveries VALUES (?, ?)', (cue_id, pack(evidence)))
    return evidence
