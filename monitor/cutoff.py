from programme.markers import resolve_marker


def resolve_cutoff(snapshot, marker_name):
    return resolve_marker(snapshot.edition.markers, marker_name)


def is_before_cutoff(block, cutoff):
    return cutoff is not None and block < cutoff
