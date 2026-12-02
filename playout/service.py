from dataclasses import asdict

from monitor.admission import admit_recovery
from monitor.correction import apply_correction, initialize_corrections, list_correction_wire, correction_attribution
from monitor.recovery import initialize_recoveries, list_orders, lookup_recovery, recovery_view
from monitor.sessions import (
    check_session_replay, get_session, initialize_sessions, open_session, parse_session, require_session,
)
from playout.cue_delivery import accept_cue_for_playout, initialize_cue_deliveries, read_cue_evidence
from playout.effects import initialize_effects, list_effects
from playout.output import initialize_drafts
from playout.position import advance, get_position, initialize_positions, start_position
from playout.requests import get_advance_request, initialize_advance_requests, parse_advance
from playout.snapshots import get_snapshot, initialize_snapshots
from programme.editions import parse_edition
from radio_http import (
    BusinessError, JsonHandler, TransportUnavailable, endpoint, fields, request_json,
    serve_main, target_path, text, transaction,
)


def initialize_playout(path):
    with transaction(path, write=True) as db:
        initialize_sessions(db)
        initialize_snapshots(db)
        initialize_positions(db)
        initialize_effects(db)
        initialize_recoveries(db)
        initialize_advance_requests(db)
        initialize_drafts(db)
        initialize_cue_deliveries(db)
        initialize_corrections(db)


def session_view(db, session, effects):
    returned = sum(effect.kind == 'skipped' for effect in effects)
    return dict(asdict(session), status='open', remaining_delay=session.initial_delay - returned,
                next_block=get_position(db, session.session_id).next_block)


def read_session_evidence(db, session_id):
    session = require_session(db, session_id)
    snapshot = get_snapshot(db, session_id)
    effects = list_effects(db, session_id)
    attribution = correction_attribution(db, session_id)
    return {
        'session': session_view(db, session, effects),
        'edition': snapshot.edition.to_wire(),
        'next_block': get_position(db, session_id).next_block,
        'effects': [effect.to_wire() for effect in effects],
        'recoveries': [recovery_view(order, effects, attribution) for order in list_orders(db, session_id)],
        'corrections': list_correction_wire(db, session_id),
    }


class PlayoutHandler(JsonHandler):
    def open_monitor(self, value):
        path = self.server.db
        requested = parse_session(value)
        with transaction(path) as db:
            existing = check_session_replay(get_session(db, requested.session_id), requested)
            if existing is not None:
                return session_view(db, existing, list_effects(db, existing.session_id))
        code, edition = request_json(self.server.peer, 'GET', target_path('/edition', edition_id=requested.edition_id))
        if code == 404:
            raise BusinessError('edition_unknown', 404)
        if code != 200:
            raise TransportUnavailable()
        with transaction(path, write=True) as db:
            session = open_session(db, requested, parse_edition(edition))
            start_position(db, session.session_id)
            return session_view(db, session, list_effects(db, session.session_id))

    def route(self, method, path, query, body):
        if method == 'POST':
            fields(query, ())
            if path == '/session':
                return self.open_monitor(body)
            with transaction(self.server.db, write=True) as db:
                if path == '/recover':
                    fields(body, ('session_id', 'recovery_id', 'quantity', 'cutoff'))
                    sid = text(body['session_id'], 'invalid_session_id')
                    return admit_recovery(db, body, get_position(db, sid).next_block)
                if path == '/advance':
                    return advance(db, parse_advance(body))
                if path == '/cue-delivery':
                    return accept_cue_for_playout(db, body)
                if path == '/recovery-correction':
                    return apply_correction(db, body)
        if method == 'GET':
            with transaction(self.server.db) as db:
                return self.read_path(db, path, query)
        raise BusinessError('route_unknown', 404)

    def read_path(self, db, path, query):
        if path in ('/session', '/effects', '/evidence'):
            fields(query, ('session_id',))
            sid = text(query['session_id'], 'invalid_session_id')
            if path == '/evidence':
                return read_session_evidence(db, sid)
            session = require_session(db, sid)
            effects = list_effects(db, sid)
            if path == '/effects':
                return {'session_id': sid, 'effects': [effect.to_wire() for effect in effects]}
            return session_view(db, session, effects)
        if path == '/recover':
            fields(query, ('session_id', 'recovery_id'))
            return lookup_recovery(db, text(query['session_id'], 'invalid_session_id'),
                                   text(query['recovery_id'], 'invalid_recovery_id'))
        if path == '/advance':
            fields(query, ('request_id',))
            request_id = text(query['request_id'], 'invalid_advance_id')
            previous = get_advance_request(db, request_id)
            if previous is None:
                raise BusinessError('advance_unknown', 404)
            return previous[1] or {'status': 'pending', 'request_id': request_id, 'effect': None, 'receipt': None}
        if path == '/cue-delivery':
            fields(query, ('cue_id',))
            result = read_cue_evidence(db, text(query['cue_id'], 'invalid_cue_id'))
            if result is None:
                raise BusinessError('cue_delivery_unknown', 404)
            return result
        raise BusinessError('route_unknown', 404)


def serve_playout(path, port=8762, peer='http://127.0.0.1:8761'):
    initialize_playout(path)
    return endpoint(PlayoutHandler, path, port, peer)


def main():
    serve_main(initialize_playout, serve_playout, 8762, 8761)


if __name__ == '__main__':
    main()
