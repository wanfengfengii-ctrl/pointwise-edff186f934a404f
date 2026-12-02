from dataclasses import dataclass

from playout.snapshots import ProgrammeSnapshot, store_snapshot
from radio_http import BusinessError, fields, integer, text


@dataclass(frozen=True)
class MonitorSession:
    session_id: str
    edition_id: str
    initial_delay: int
    credit_correction: bool = False


def parse_session(value):
    fields(value, ('session_id', 'edition_id', 'initial_delay'), ('credit_correction',))
    credit_correction = value.get('credit_correction', False)
    if type(credit_correction) is not bool:
        raise BusinessError('invalid_credit_correction', 400)
    return MonitorSession(
        text(value['session_id'], 'invalid_session_id'),
        text(value['edition_id'], 'invalid_edition_id'),
        integer(value['initial_delay'], 'invalid_initial_delay', 0),
        credit_correction,
    )


def initialize_sessions(db):
    db.execute('''CREATE TABLE IF NOT EXISTS sessions (
        session_id TEXT PRIMARY KEY, edition_id TEXT NOT NULL, initial_delay INTEGER NOT NULL,
        credit_correction INTEGER NOT NULL DEFAULT 0
    )''')
    columns = {row['name'] for row in db.execute('PRAGMA table_info(sessions)')}
    if 'credit_correction' not in columns:
        db.execute('ALTER TABLE sessions ADD COLUMN credit_correction INTEGER NOT NULL DEFAULT 0')


def _session_from_row(row):
    data = dict(row)
    data['credit_correction'] = bool(data.get('credit_correction', 0))
    return MonitorSession(**data)


def get_session(db, session_id):
    row = db.execute('SELECT * FROM sessions WHERE session_id = ?', (session_id,)).fetchone()
    return _session_from_row(row) if row else None


def require_session(db, session_id):
    session = get_session(db, session_id)
    if session is None:
        raise BusinessError('session_unknown', 404)
    return session


def check_session_replay(existing, requested):
    if existing is not None and existing != requested:
        raise BusinessError('session_parameters_changed', 409)
    return existing


def open_session(db, requested, edition):
    existing = check_session_replay(get_session(db, requested.session_id), requested)
    if existing is not None:
        return existing
    if edition.edition_id != requested.edition_id:
        raise BusinessError('edition_identity_changed', 409)
    db.execute('INSERT INTO sessions VALUES (?, ?, ?, ?)', (
        requested.session_id, requested.edition_id, requested.initial_delay,
        int(requested.credit_correction),
    ))
    store_snapshot(db, ProgrammeSnapshot(requested.session_id, edition))
    return requested
