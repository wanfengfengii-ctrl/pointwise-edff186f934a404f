from dataclasses import dataclass
import json

from monitor.cutoff import is_before_cutoff
from playout.effects import list_effects
from radio_http import BusinessError, pack


@dataclass(frozen=True)
class RecoveryOrder:
    recovery_id: str
    session_id: str
    quantity: int
    cutoff: str
    cutoff_block: int | None
    initial_blocks: tuple[int, ...] = ()
    rejection: str | None = None


def initialize_recoveries(db):
    db.execute('''CREATE TABLE IF NOT EXISTS recoveries (
        recovery_id TEXT PRIMARY KEY, session_id TEXT NOT NULL, quantity INTEGER NOT NULL,
        cutoff TEXT NOT NULL, cutoff_block INTEGER, initial_blocks TEXT NOT NULL, rejection TEXT
    )''')
    db.execute('CREATE INDEX IF NOT EXISTS recovery_session ON recoveries (session_id)')


def unpack_order(row):
    data = dict(row)
    data['initial_blocks'] = tuple(json.loads(data['initial_blocks']))
    return RecoveryOrder(**data)


def get_order(db, recovery_id):
    row = db.execute('SELECT * FROM recoveries WHERE recovery_id = ?', (recovery_id,)).fetchone()
    return unpack_order(row) if row else None


def list_orders(db, session_id):
    rows = db.execute('SELECT * FROM recoveries WHERE session_id = ? ORDER BY recovery_id', (session_id,))
    return [unpack_order(row) for row in rows]


def record_recovery_order(db, order):
    db.execute('INSERT INTO recoveries VALUES (?, ?, ?, ?, ?, ?, ?)', (
        order.recovery_id, order.session_id, order.quantity, order.cutoff,
        order.cutoff_block, pack(order.initial_blocks), order.rejection,
    ))


def effective_recovery_id(effect, attribution):
    if attribution:
        return attribution.get(effect.request_id, effect.recovery_id)
    return effect.recovery_id


def count_recovered_blocks(order, effects, attribution=None):
    if order.rejection is not None:
        return 0
    return len({effect.block for effect in effects if (
        effect.session_id == order.session_id and effect.kind == 'skipped'
        and effective_recovery_id(effect, attribution) == order.recovery_id
        and is_before_cutoff(effect.block, order.cutoff_block)
    )})


def recovery_view(order, effects, attribution=None):
    actual = count_recovered_blocks(order, effects, attribution)
    if order.rejection is not None:
        status = 'rejected'
    elif actual == order.quantity:
        status = 'completed'
    elif actual:
        status = 'partial'
    else:
        status = 'accepted'
    return {
        'status': status, 'reason': order.rejection,
        'recovery_id': order.recovery_id, 'session_id': order.session_id,
        'quantity': order.quantity, 'cutoff': order.cutoff, 'cutoff_block': order.cutoff_block,
        'initial_blocks': list(order.initial_blocks), 'actual': actual,
        'receipt': None if order.rejection else f'recovery:{order.recovery_id}',
        'completion_receipt': f'recovery-complete:{order.recovery_id}' if status == 'completed' else None,
    }


def lookup_recovery(db, session_id, recovery_id):
    order = get_order(db, recovery_id)
    if order is None or order.session_id != session_id:
        raise BusinessError('recovery_unknown', 404)
    from monitor.correction import correction_attribution
    return recovery_view(order, list_effects(db, session_id), correction_attribution(db, session_id))
