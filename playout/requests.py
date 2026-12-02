from dataclasses import dataclass
import json

from radio_http import BusinessError, fields, integer, pack, text


@dataclass(frozen=True)
class AdvanceRequest:
    request_id: str
    session_id: str
    expected_block: int | None
    skip_hint: dict | None

    def parameters(self):
        return {'session_id': self.session_id, 'expected_block': self.expected_block, 'skip_hint': self.skip_hint}


def parse_advance(value):
    fields(value, ('request_id', 'session_id'), ('expected_block', 'skip_hint'))
    request_id = text(value['request_id'], 'invalid_advance_id')
    session_id = text(value['session_id'], 'invalid_session_id')
    expected = integer(value['expected_block'], 'invalid_expected_block') if 'expected_block' in value else None
    hint = None
    if 'skip_hint' in value:
        supplied = fields(value['skip_hint'], ('block', 'recovery_id'))
        hint = {
            'block': integer(supplied['block'], 'invalid_hint_block'),
            'recovery_id': text(supplied['recovery_id'], 'invalid_recovery_id'),
        }
    return AdvanceRequest(request_id, session_id, expected, hint)


def initialize_advance_requests(db):
    db.execute('''CREATE TABLE IF NOT EXISTS advance_requests (
        request_id TEXT PRIMARY KEY, parameters TEXT NOT NULL, result TEXT
    )''')


def get_advance_request(db, request_id):
    row = db.execute('SELECT parameters, result FROM advance_requests WHERE request_id = ?', (request_id,)).fetchone()
    if row is None:
        return None
    return json.loads(row['parameters']), json.loads(row['result']) if row['result'] else None


def bind_advance_request(db, request):
    current = get_advance_request(db, request.request_id)
    if current is None:
        db.execute('INSERT INTO advance_requests VALUES (?, ?, NULL)', (request.request_id, pack(request.parameters())))
        return None
    parameters, result = current
    if parameters != request.parameters():
        raise BusinessError('advance_parameters_changed', 409)
    return result


def record_advance_receipt(db, request, outcome):
    db.execute('UPDATE advance_requests SET result = ? WHERE request_id = ?', (pack(outcome), request.request_id))
