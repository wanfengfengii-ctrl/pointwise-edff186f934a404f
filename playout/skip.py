from monitor.cutoff import is_before_cutoff
from playout.effects import BlockEffect
from programme.silence import is_declared_silence


def validate_skip_action(block, declared, draft, order, remaining):
    return (
        order is not None and order.rejection is None and remaining > 0
        and is_before_cutoff(block.block, order.cutoff_block)
        and draft is None and is_declared_silence(block, declared)
    )


def build_skip_effect(session_id, request_id, block, order):
    return BlockEffect(
        session_id, block.block, request_id, 'skipped', (),
        reason='delay_recovery', recovery_id=order.recovery_id,
    )
