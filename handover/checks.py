from collections import Counter

from programme.markers import resolve_marker
from radio_http import BusinessError


def validate_segment_coverage(edition, evidence, marker):
    end = resolve_marker(edition.markers, marker)
    effects = [effect for effect in evidence['effects'] if effect['block'] <= end]
    if evidence['next_block'] <= end or [effect['block'] for effect in effects] != list(range(1, end + 1)):
        raise BusinessError('segment_incomplete')
    sid = evidence['session']['session_id']
    if evidence['session']['edition_id'] != edition.edition_id or any(effect['session_id'] != sid for effect in effects):
        raise BusinessError('evidence_identity_mismatch')
    return end, effects


def correction_attribution(evidence):
    """Map original advance request ids to their effective recovery ids and correction ids."""
    by_request = {}
    correction_by_request = {}
    for correction in evidence.get('corrections') or []:
        request_id = correction.get('request_id')
        effective_id = correction.get('effective_recovery_id')
        if isinstance(request_id, str) and isinstance(effective_id, str):
            by_request[request_id] = effective_id
            correction_by_request[request_id] = correction.get('correction_id')
    return by_request, correction_by_request


def effective_recovery_id(effect, attribution):
    return attribution.get(effect['request_id'], effect['recovery_id'])


def validate_recovery_settlement(evidence, end, segment_effects):
    attribution, _ = correction_attribution(evidence)
    orders = {order['recovery_id']: order for order in evidence['recoveries'] if order['status'] != 'rejected'}
    related = {key for key, order in orders.items() if order['cutoff_block'] <= end}
    related.update(
        effective_recovery_id(effect, attribution)
        for effect in segment_effects if effect['kind'] == 'skipped'
    )
    counts = Counter()
    for effect in evidence['effects']:
        if effect['kind'] != 'skipped':
            continue
        key = effective_recovery_id(effect, attribution)
        if key not in related:
            continue
        order = orders.get(key)
        if order is None or effect['reason'] != 'delay_recovery' or effect['block'] >= order['cutoff_block']:
            raise BusinessError('recovery_evidence_invalid')
        if effect['session_id'] != order['session_id']:
            raise BusinessError('recovery_evidence_invalid')
        counts[key] += 1
    result = []
    for key in sorted(related):
        order = orders[key]
        if order['status'] != 'completed' or counts[key] != order['quantity'] or counts[key] != order['actual']:
            raise BusinessError('recovery_unsettled')
        result.append(order)
    return result
