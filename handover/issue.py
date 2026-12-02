from dataclasses import dataclass

from handover.checks import (
    correction_attribution, validate_recovery_settlement, validate_segment_coverage,
)
from handover.readback import get_issued_report
from handover.timeline import build_timeline
from programme.editions import parse_edition
from radio_http import BusinessError, TransportUnavailable, fields, pack, text, transaction


@dataclass(frozen=True)
class HandoverReceipt:
    report_id: str
    session_id: str
    marker: str

    def to_wire(self):
        return {'report_id': self.report_id, 'session_id': self.session_id, 'marker': self.marker,
                'receipt': f'handover:{self.report_id}'}


def initialize_reports(db):
    db.execute('CREATE TABLE IF NOT EXISTS reports (report_id TEXT PRIMARY KEY, report TEXT NOT NULL)')


def replay_issued(db, request):
    existing = get_issued_report(db, request.report_id)
    if existing is not None and (existing['session_id'], existing['marker']) != (request.session_id, request.marker):
        raise BusinessError('report_parameters_changed', 409)
    return existing


def issue_handover(path, value, fetch_evidence, freshness_gate=None):
    fields(value, ('report_id', 'session_id', 'marker'))
    request = HandoverReceipt(
        text(value['report_id'], 'invalid_report_id'),
        text(value['session_id'], 'invalid_session_id'),
        text(value['marker'], 'invalid_marker_name'),
    )
    with transaction(path) as db:
        existing = replay_issued(db, request)
    if existing is not None:
        return existing
    try:
        evidence = fetch_evidence(request.session_id)
    except TransportUnavailable:
        return {'status': 'pending', 'reason': 'evidence_unavailable', 'receipt': None}
    if evidence['session']['session_id'] != request.session_id:
        raise BusinessError('evidence_identity_mismatch')
    if freshness_gate is not None:
        pending = freshness_gate(request.session_id, evidence)
        if pending is not None:
            return pending
    edition = parse_edition(evidence['edition'])
    end, effects = validate_segment_coverage(edition, evidence, request.marker)
    recoveries = validate_recovery_settlement(evidence, end, effects)
    attribution, _correction_by_request = correction_attribution(evidence)
    timeline = build_timeline(edition, effects, recoveries, attribution)
    report = dict(request.to_wire(), status='issued', edition_id=edition.edition_id,
                  programme_id=edition.programme_id, block_ms=edition.block_ms, end_block=end,
                  timeline=timeline, recoveries=recoveries)
    used_correction_id = None
    settled_ids = {order['recovery_id'] for order in recoveries}
    for correction in evidence.get('corrections') or []:
        if correction.get('effective_recovery_id') in settled_ids:
            used_correction_id = correction.get('correction_id')
            break
    if used_correction_id is not None:
        report['correction_id'] = used_correction_id
    with transaction(path, write=True) as db:
        existing = replay_issued(db, request)
        if existing is not None:
            return existing
        db.execute('INSERT INTO reports VALUES (?, ?)', (request.report_id, pack(report)))
    return report
