from dataclasses import dataclass

from editorial.dispatch import read_cue_delivery, send_cue
from editorial.placement import CueTarget, matches_cue_evidence, parse_cue_payload, validate_cue_target
from editorial.receipts import bind_cue_request, read_cue_receipt, record_cue_outcome
from programme.editions import get_edition
from radio_http import transaction


@dataclass(frozen=True)
class CueRequest:
    cue_id: str
    target: CueTarget
    content: str
    source_id: str

    @classmethod
    def from_wire(cls, value):
        value = parse_cue_payload(value)
        target = CueTarget(value['session_id'], value['block'])
        return cls(value['cue_id'], target, value['content'], value['source_id'])

    def to_wire(self):
        return {
            'cue_id': self.cue_id, 'session_id': self.target.session_id, 'block': self.target.block,
            'content': self.content, 'source_id': self.source_id,
        }


def submit_cue(path, peer, value):
    request = CueRequest.from_wire(value)
    with transaction(path, write=True) as db:
        bind_cue_request(db, request.to_wire())
    return resume_cue(path, peer, request.cue_id)


def resume_cue(path, peer, cue_id):
    with transaction(path) as db:
        current = read_cue_receipt(db, cue_id)
    if current.status != 'pending':
        return current.to_wire()
    observation = read_cue_delivery(peer, cue_id)
    if observation.status == 'unknown':
        observation = send_cue(peer, current.request)
    with transaction(path, write=True) as db:
        current = read_cue_receipt(db, cue_id)
        evidence = observation.evidence
        if current.status != 'pending' or evidence is None or not matches_cue_evidence(current.request, evidence):
            return current.to_wire()
        if evidence['status'] == 'confirmed':
            edition = get_edition(db, evidence['edition_id'])
            target = CueRequest.from_wire(current.request).target
            if edition is None or not validate_cue_target(target, edition):
                return current.to_wire()
        return record_cue_outcome(db, cue_id, evidence).to_wire()
