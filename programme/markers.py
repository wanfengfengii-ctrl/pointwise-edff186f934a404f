from dataclasses import asdict, dataclass

from radio_http import BusinessError, fields, integer, text


@dataclass(frozen=True)
class Marker:
    name: str
    block: int

    def to_wire(self):
        return asdict(self)


def validate_markers(values, blocks):
    if not isinstance(values, list) or not values:
        raise BusinessError('markers_required')
    markers = {}
    source_numbers = {block.block for block in blocks}
    for value in values:
        fields(value, ('name', 'block'))
        name = text(value['name'], 'invalid_marker_name')
        block = integer(value['block'], 'invalid_marker_number')
        if name in markers:
            raise BusinessError('duplicate_marker')
        if block not in source_numbers:
            raise BusinessError('marker_block_missing')
        markers[name] = Marker(name, block)
    return tuple(markers[name] for name in sorted(markers))


def resolve_marker(markers, name):
    for marker in markers:
        if marker.name == name:
            return marker.block
    raise BusinessError('marker_unknown')
