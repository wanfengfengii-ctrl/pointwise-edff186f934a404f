from editorial.service import initialize_desk
from playout.service import initialize_playout
from tests.support import RadioCase, sample


class HandoverTests(RadioCase):
    def test_early_handover(self):
        self.prepare()
        self.step(1)
        error = self.call(self.desk, 'POST', '/handover', self.report_request(), code=422)
        self.assertEqual(('segment_incomplete', None), (error['reason'], error['receipt']))
        self.assertEqual('unknown', self.call(self.desk, 'GET', '/handover', code=404, report_id='H')['status'])
        for n in range(2, 6):
            self.step(n)
        report = self.issue()
        self.assertEqual('handover:H', report['receipt'])
        self.assertEqual([1, 2, 3, 4, 5], [row['block'] for row in report['timeline']])

    def test_readback_after_restart(self):
        self.prepare()
        self.recover()
        self.call(self.desk, 'POST', '/cue', self.cue_request())
        for n in range(1, 6):
            self.step(n)
        initial = self.issue()
        self.assertEqual('evening-v1', initial['edition_id'])
        self.assertEqual('contact-script', initial['timeline'][1]['effect']['parts'][1]['source_id'])
        self.assertEqual('v1-pause-a', initial['timeline'][1]['source']['source_id'])
        self.assertEqual('R', initial['timeline'][3]['recovery']['recovery_id'])
        self.assertEqual('v1-close', initial['timeline'][4]['effect']['parts'][0]['source_id'])
        self.call(self.desk, 'POST', '/edition', sample('evening-next.json'))
        initialize_desk(self.desk_db)
        initialize_playout(self.player_db)
        self.restart_desk()
        self.restart_player()
        self.assertEqual(initial, self.call(self.desk, 'GET', '/handover', report_id='H'))
        self.player_resources.close()
        self.assertEqual(initial, self.issue())
        changed = dict(self.report_request(), marker='other')
        error = self.call(self.desk, 'POST', '/handover', changed, code=409)
        self.assertEqual('report_parameters_changed', error['reason'])

    def test_segment_with_unsettled_attributable_recovery(self):
        edition = sample()
        edition['markers'].append({'name': 'early', 'block': 3})
        self.prepare(edition, delay=2)
        self.assertEqual('accepted', self.recover(quantity=2)['status'])
        for n in range(1, 4):
            self.step(n)
        early = dict(self.report_request(), marker='early')
        error = self.call(self.desk, 'POST', '/handover', early, code=422)
        self.assertEqual('recovery_unsettled', error['reason'])
        self.assertEqual('unknown', self.call(self.desk, 'GET', '/handover', code=404, report_id='H')['status'])
        self.step(4)
        report = self.call(self.desk, 'POST', '/handover', early)
        self.assertEqual([1, 2, 3], [row['block'] for row in report['timeline']])
        self.assertEqual(2, report['recoveries'][0]['actual'])
