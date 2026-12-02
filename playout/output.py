from dataclasses import dataclass

from playout.effects import BlockEffect


@dataclass(frozen=True)
class PlayoutDraft:
    cue_id: str
    session_id: str
    edition_id: str
    block: int
    content: str
    source_id: str


def initialize_drafts(db):
    db.execute('''CREATE TABLE IF NOT EXISTS drafts (
        cue_id TEXT PRIMARY KEY, session_id TEXT NOT NULL, edition_id TEXT NOT NULL,
        block INTEGER NOT NULL, content TEXT NOT NULL, source_id TEXT NOT NULL,
        UNIQUE (session_id, block)
    )''')


def store_playout_draft(db, draft):
    db.execute('INSERT INTO drafts VALUES (?, ?, ?, ?, ?, ?)', (
        draft.cue_id, draft.session_id, draft.edition_id, draft.block, draft.content, draft.source_id,
    ))


def get_playout_draft(db, session_id, block):
    row = db.execute('SELECT * FROM drafts WHERE session_id = ? AND block = ?', (session_id, block)).fetchone()
    return PlayoutDraft(**dict(row)) if row else None


def occupied_blocks(db, session_id, start):
    rows = db.execute('SELECT block FROM drafts WHERE session_id = ? AND block >= ?', (session_id, start))
    return {row['block'] for row in rows}


def build_output_effect(session_id, request_id, block, draft):
    parts = [{'kind': 'programme', 'content': block.content, 'source_id': block.source_id}]
    if draft is not None:
        parts.append({
            'kind': 'cue', 'content': draft.content, 'source_id': draft.source_id, 'cue_id': draft.cue_id,
        })
    return BlockEffect(session_id, block.block, request_id, 'output', tuple(parts))
