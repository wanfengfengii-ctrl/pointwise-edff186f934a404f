from editorial.service import initialize_desk
from playout.service import initialize_playout
from tests.support import RadioCase, sample


class PreparationTests(RadioCase):
    def test_reinitialize_keeps_edition(self):
        source = sample()
        source['blocks'][0].update(content='社区站用户录入稿', source_id='locally-authored')
        opened = self.prepare(source, delay=3)
        initialize_desk(self.desk_db)
        initialize_playout(self.player_db)
        self.restart_desk()
        self.restart_player()
        self.assertEqual(source, self.call(self.desk, 'GET', '/edition', edition_id='evening-v1'))
        self.assertEqual(opened, self.call(self.player, 'GET', '/session', session_id='S'))
        self.assertEqual((3, 3, 1), (opened['initial_delay'], opened['remaining_delay'], opened['next_block']))
        self.assertEqual('locally-authored', self.step(1)['effect']['parts'][0]['source_id'])

    def test_pinned_edition(self):
        self.prepare()
        self.call(self.desk, 'POST', '/edition', sample('evening-next.json'))
        self.restart_player()
        opened = self.call(self.player, 'GET', '/session', session_id='S')
        self.assertEqual('evening-v1', opened['edition_id'])
        self.assertEqual('v1-opening', self.step(1)['effect']['parts'][0]['source_id'])
        self.assertEqual('v2-interview', self.call(self.desk, 'GET', '/edition', edition_id='evening-v2')['blocks'][1]['source_id'])
        changed = {'session_id': 'S', 'edition_id': 'evening-v2', 'initial_delay': 1}
        self.assertEqual('session_parameters_changed', self.call(self.player, 'POST', '/session', changed, code=409)['reason'])

    def test_missing_marker_block(self):
        edition = sample()
        edition['markers'][0]['block'] = 6
        error = self.call(self.desk, 'POST', '/edition', edition, code=422)
        self.assertEqual('marker_block_missing', error['reason'])
        self.assertEqual('unknown', self.call(self.desk, 'GET', '/edition', code=404, edition_id='evening-v1')['status'])
        error = self.call(self.player, 'POST', '/session', {'session_id': 'S', 'edition_id': 'evening-v1',
                                                          'initial_delay': 1}, code=404)
        self.assertEqual('edition_unknown', error['reason'])
        self.assertEqual('unknown', self.call(self.player, 'GET', '/session', code=404, session_id='S')['status'])

    def test_source_validation_is_atomic(self):
        bad = sample()
        bad['blocks'][0]['duration_ms'] = 999
        self.assertEqual('mixed_block_duration', self.call(self.desk, 'POST', '/edition', bad, code=422)['reason'])
        bad = sample()
        bad['blocks'][1]['block'] = 1
        self.assertEqual('blocks_out_of_order', self.call(self.desk, 'POST', '/edition', bad, code=422)['reason'])
        bad = sample()
        bad['silence'] = [1, 4]
        self.assertEqual('silence_contains_programme', self.call(self.desk, 'POST', '/edition', bad, code=422)['reason'])
        good = sample()
        self.assertEqual(good, self.call(self.desk, 'POST', '/edition', good))
        good['blocks'][0]['content'] = 'changed'
        self.assertEqual('edition_already_frozen', self.call(self.desk, 'POST', '/edition', good, code=409)['reason'])
