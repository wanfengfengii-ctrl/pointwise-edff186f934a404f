from dataclasses import asdict, dataclass

from radio_http import BusinessError, fields, integer, text


@dataclass(frozen=True)
class SourceBlock:
    block: int
    duration_ms: int
    content: str
    source_id: str

    def to_wire(self):
        return asdict(self)


def validate_blocks(values, block_ms):
    if not isinstance(values, list) or not values:
        raise BusinessError('blocks_required')
    blocks = []
    for number, value in enumerate(values, start=1):
        fields(value, ('block', 'duration_ms', 'content', 'source_id'))
        block = integer(value['block'], 'invalid_block_number')
        if block != number:
            raise BusinessError('blocks_out_of_order')
        duration = integer(value['duration_ms'], 'invalid_block_duration')
        if duration != block_ms:
            raise BusinessError('mixed_block_duration')
        content = text(value['content'], 'invalid_source_content', blank=True, limit=65536)
        source = text(value['source_id'], 'invalid_source_id')
        blocks.append(SourceBlock(block, duration, content, source))
    return tuple(blocks)
