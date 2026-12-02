from dataclasses import dataclass

from radio_http import fields, integer, text


@dataclass(frozen=True)
class CueTarget:
    session_id: str
    block: int


def validate_cue_target(target, edition):
    return 1 <= target.block <= len(edition.blocks) and edition.blocks[target.block - 1].block == target.block


def parse_cue_payload(value):
    fields(value, ('cue_id', 'session_id', 'block', 'content', 'source_id'))
    return {
        'cue_id': text(value['cue_id'], 'invalid_cue_id'),
        'session_id': text(value['session_id'], 'invalid_session_id'),
        'block': integer(value['block'], 'invalid_cue_block'),
        'content': text(value['content'], 'invalid_cue_content', limit=65536),
        'source_id': text(value['source_id'], 'invalid_cue_source_id'),
    }


def matches_cue_evidence(request, evidence):
    if evidence.get('request') != request:
        return False
    if evidence.get('status') == 'confirmed':
        return isinstance(evidence.get('edition_id'), str) and evidence.get('reason') is None
    return evidence.get('status') == 'rejected' and evidence.get('reason') in {
        'session_unknown', 'target_unknown', 'target_skipped', 'target_output',
        'target_occupied', 'recovery_would_fail',
    }
