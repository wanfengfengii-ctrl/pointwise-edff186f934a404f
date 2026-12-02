from dataclasses import dataclass
import json

from programme.editions import Edition, parse_edition
from radio_http import BusinessError, pack


@dataclass(frozen=True)
class ProgrammeSnapshot:
    session_id: str
    edition: Edition


def initialize_snapshots(db):
    db.execute('CREATE TABLE IF NOT EXISTS snapshots (session_id TEXT PRIMARY KEY, edition TEXT NOT NULL)')


def store_snapshot(db, snapshot):
    db.execute('INSERT INTO snapshots VALUES (?, ?)', (snapshot.session_id, pack(snapshot.edition.to_wire())))


def get_snapshot(db, session_id):
    row = db.execute('SELECT edition FROM snapshots WHERE session_id = ?', (session_id,)).fetchone()
    if row is None:
        raise BusinessError('session_unknown', 404)
    return ProgrammeSnapshot(session_id, parse_edition(json.loads(row['edition'])))
