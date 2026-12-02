from dataclasses import dataclass


@dataclass(frozen=True)
class TimelineRow:
    block: int
    source: dict
    effect: dict
    recovery: dict | None

    def to_wire(self):
        return {'block': self.block, 'source': self.source, 'effect': self.effect, 'recovery': self.recovery}


def build_timeline(edition, effects, recoveries):
    by_id = {order['recovery_id']: order for order in recoveries}
    rows = []
    for effect in effects:
        source = edition.blocks[effect['block'] - 1]
        order = by_id.get(effect['recovery_id'])
        recovery = None if order is None else {
            'recovery_id': order['recovery_id'], 'cutoff': order['cutoff'], 'cutoff_block': order['cutoff_block'],
        }
        rows.append(TimelineRow(source.block, source.to_wire(), effect, recovery))
    return [row.to_wire() for row in rows]
