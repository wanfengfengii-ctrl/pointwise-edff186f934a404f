from contextlib import ExitStack
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock
import unittest

from editorial.service import serve_desk
from playout.service import serve_playout
from radio_http import JsonHandler, endpoint, request_json, running, server_url, target_path


SAMPLES = Path(__file__).resolve().parents[1] / 'samples'


def sample(name='evening.json'):
    return json.loads((SAMPLES / name).read_text(encoding='utf-8'))


class RelayHandler(JsonHandler):
    def route(self, method, path, query, body):
        with self.server.lock:
            pending = self.server.rules.get((method, path), [])
            mode = pending.pop(0) if pending else None
            peer = self.server.peer
        if mode == 'before':
            self.close_connection = True
            return None
        result = request_json(peer, method, self.path, body)
        if mode == 'after':
            self.close_connection = True
            return None
        return result


class RadioCase(unittest.TestCase):
    def setUp(self):
        self.resources = ExitStack()
        self.addCleanup(self.resources.close)
        directory = Path(self.resources.enter_context(TemporaryDirectory()))
        self.desk_db = directory / 'editorial.sqlite'
        self.player_db = directory / 'playout.sqlite'
        self.relay_server = endpoint(RelayHandler, None, 0, '')
        self.relay_server.lock = Lock()
        self.relay_server.rules = {}
        self.link = self.resources.enter_context(running(self.relay_server))
        self.desk_resources = self.resources.enter_context(ExitStack())
        self.player_resources = self.resources.enter_context(ExitStack())
        self.restart_desk()
        self.restart_player()

    def restart_desk(self):
        self.desk_resources.close()
        self.desk_server = serve_desk(self.desk_db, 0, self.link)
        self.desk = self.desk_resources.enter_context(running(self.desk_server))
        if hasattr(self, 'player_server'):
            self.player_server.peer = self.desk

    def restart_player(self):
        self.player_resources.close()
        self.player_server = serve_playout(self.player_db, 0, self.desk)
        self.player = self.player_resources.enter_context(running(self.player_server))
        with self.relay_server.lock:
            self.relay_server.peer = server_url(self.player_server)

    def drop(self, method, path, mode):
        with self.relay_server.lock:
            self.relay_server.rules.setdefault((method, path), []).append(mode)

    def call(self, peer, method, path, body=None, code=200, **query):
        actual, result = request_json(peer, method, target_path(path, **query), body)
        self.assertEqual(code, actual, (method, path, result))
        return result

    def prepare(self, edition=None, delay=1, session_id='S'):
        edition = sample() if edition is None else edition
        self.call(self.desk, 'POST', '/edition', edition)
        return self.call(self.player, 'POST', '/session', {
            'session_id': session_id, 'edition_id': edition['edition_id'], 'initial_delay': delay,
        })

    def recover(self, quantity=1, cutoff='end', recovery_id='R'):
        return self.call(self.player, 'POST', '/recover', {'session_id': 'S', 'recovery_id': recovery_id,
                                                          'quantity': quantity, 'cutoff': cutoff})

    def recovery(self, recovery_id='R'):
        return self.call(self.player, 'GET', '/recover', session_id='S', recovery_id=recovery_id)

    def cue_request(self, block=2):
        return {'cue_id': 'C', 'session_id': 'S', 'block': block,
                'content': '本段服务电话已更新', 'source_id': 'contact-script'}

    def advance_request(self, number, **options):
        return dict(request_id=f'A{number}', session_id='S', **options)

    def step(self, number, peer=None, **options):
        return self.call(peer or self.player, 'POST', '/advance', self.advance_request(number, **options))

    def effects(self):
        return self.call(self.player, 'GET', '/effects', session_id='S')['effects']

    def report_request(self):
        return {'report_id': 'H', 'session_id': 'S', 'marker': 'end'}

    def issue(self):
        return self.call(self.desk, 'POST', '/handover', self.report_request())
