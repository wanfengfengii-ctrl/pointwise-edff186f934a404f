from radio_http import BusinessError, integer


def validate_silence(values, blocks):
    if not isinstance(values, list):
        raise BusinessError('invalid_silence_declarations')
    declared = set()
    for value in values:
        number = integer(value, 'invalid_silence_block')
        if number > len(blocks):
            raise BusinessError('silence_block_missing')
        if number in declared:
            raise BusinessError('duplicate_silence_block')
        if blocks[number - 1].content != '':
            raise BusinessError('silence_contains_programme')
        declared.add(number)
    return frozenset(declared)


def is_declared_silence(block, declared):
    return block.block in declared and block.content == ''
