from dataclasses import dataclass

from radio_http import TransportUnavailable, request_json, target_path


@dataclass(frozen=True)
class DeliveryObservation:
    status: str
    evidence: dict | None = None


def observe_delivery(peer, method, path, request=None):
    try:
        code, value = request_json(peer, method, path, request)
    except TransportUnavailable:
        return DeliveryObservation('unavailable')
    if code == 200:
        return DeliveryObservation('observed', value)
    if code == 404 and value.get('reason') == 'cue_delivery_unknown':
        return DeliveryObservation('unknown')
    return DeliveryObservation('unavailable')


def send_cue(peer, request):
    return observe_delivery(peer, 'POST', '/cue-delivery', request)


def read_cue_delivery(peer, cue_id):
    return observe_delivery(peer, 'GET', target_path('/cue-delivery', cue_id=cue_id))
