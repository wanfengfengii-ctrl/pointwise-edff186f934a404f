from dataclasses import dataclass
import json

from programme.blocks import SourceBlock, validate_blocks
from programme.markers import Marker, validate_markers
from programme.silence import validate_silence
from radio_http import BusinessError, fields, integer, pack, text


@dataclass(frozen=True)
class Edition:
    edition_id: str
    programme_id: str
    block_ms: int
    blocks: tuple[SourceBlock, ...]
    markers: tuple[Marker, ...]
    silence: frozenset[int]

    def to_wire(self):
        return {
            'edition_id': self.edition_id,
            'programme_id': self.programme_id,
            'block_ms': self.block_ms,
            'blocks': [block.to_wire() for block in self.blocks],
            'markers': [marker.to_wire() for marker in self.markers],
            'silence': sorted(self.silence),
        }


def parse_edition(value):
    fields(value, ('edition_id', 'programme_id', 'block_ms', 'blocks', 'markers', 'silence'))
    edition_id = text(value['edition_id'], 'invalid_edition_id')
    programme_id = text(value['programme_id'], 'invalid_programme_id')
    block_ms = integer(value['block_ms'], 'invalid_block_duration')
    blocks = validate_blocks(value['blocks'], block_ms)
    markers = validate_markers(value['markers'], blocks)
    silence = validate_silence(value['silence'], blocks)
    return Edition(edition_id, programme_id, block_ms, blocks, markers, silence)


def initialize_editions(db):
    db.execute('CREATE TABLE IF NOT EXISTS editions (edition_id TEXT PRIMARY KEY, edition TEXT NOT NULL)')


def freeze_edition(db, value):
    edition = parse_edition(value)
    existing = get_edition(db, edition.edition_id)
    if existing is not None:
        if edition != existing:
            raise BusinessError('edition_already_frozen', 409)
        return existing
    db.execute('INSERT INTO editions VALUES (?, ?)', (edition.edition_id, pack(edition.to_wire())))
    return edition


def get_edition(db, edition_id):
    row = db.execute('SELECT edition FROM editions WHERE edition_id = ?', (edition_id,)).fetchone()
    return parse_edition(json.loads(row['edition'])) if row else None
