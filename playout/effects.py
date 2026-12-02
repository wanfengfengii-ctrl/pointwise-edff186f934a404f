from dataclasses import asdict, dataclass
import json

from radio_http import pack


@dataclass(frozen=True)
class BlockEffect:
    session_id: str
    block: int
    request_id: str
    kind: str
    parts: tuple[dict, ...]
    reason: str | None = None
    recovery_id: str | None = None

    def to_wire(self):
        value = asdict(self)
        value['parts'] = list(value['parts'])
        return value


def initialize_effects(db):
    db.execute('''CREATE TABLE IF NOT EXISTS effects (
        session_id TEXT NOT NULL, block INTEGER NOT NULL, request_id TEXT NOT NULL UNIQUE,
        effect TEXT NOT NULL, PRIMARY KEY (session_id, block)
    )''')


def record_effect(db, effect):
    db.execute('INSERT INTO effects VALUES (?, ?, ?, ?)', (
        effect.session_id, effect.block, effect.request_id, pack(effect.to_wire()),
    ))


def unpack_effect(row):
    value = json.loads(row['effect'])
    value['parts'] = tuple(value['parts'])
    return BlockEffect(**value)


def get_effect(db, session_id, block):
    row = db.execute('SELECT effect FROM effects WHERE session_id = ? AND block = ?', (session_id, block)).fetchone()
    return unpack_effect(row) if row else None


def list_effects(db, session_id):
    rows = db.execute('SELECT effect FROM effects WHERE session_id = ? ORDER BY block', (session_id,))
    return [unpack_effect(row) for row in rows]
