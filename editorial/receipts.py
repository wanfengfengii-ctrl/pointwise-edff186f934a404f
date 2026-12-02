from dataclasses import dataclass
import json

from radio_http import BusinessError, pack


@dataclass(frozen=True)
class CueReceipt:
    request: dict
    status: str
    edition_id: str | None = None
    reason: str | None = None

    def to_wire(self):
        return dict(self.request, status=self.status, edition_id=self.edition_id, reason=self.reason,
                    receipt=f'cue:{self.request["cue_id"]}' if self.status == 'confirmed' else None)


def initialize_cue_receipts(db):
    db.execute('CREATE TABLE IF NOT EXISTS cue_requests (cue_id TEXT PRIMARY KEY, request TEXT NOT NULL, outcome TEXT)')


def bind_cue_request(db, request):
    cue_id = request['cue_id']
    row = db.execute('SELECT request FROM cue_requests WHERE cue_id = ?', (cue_id,)).fetchone()
    if row is None:
        db.execute('INSERT INTO cue_requests VALUES (?, ?, NULL)', (cue_id, pack(request)))
    elif json.loads(row['request']) != request:
        raise BusinessError('cue_parameters_changed', 409)


def read_cue_receipt(db, cue_id):
    row = db.execute('SELECT request, outcome FROM cue_requests WHERE cue_id = ?', (cue_id,)).fetchone()
    if row is None:
        raise BusinessError('cue_unknown', 404)
    outcome = json.loads(row['outcome']) if row['outcome'] is not None else {'status': 'pending'}
    return CueReceipt(json.loads(row['request']), **outcome)


def record_cue_outcome(db, cue_id, evidence):
    outcome = {key: evidence[key] for key in ('status', 'reason', 'edition_id')}
    db.execute('UPDATE cue_requests SET outcome = ? WHERE cue_id = ? AND outcome IS NULL', (pack(outcome), cue_id))
    return read_cue_receipt(db, cue_id)
