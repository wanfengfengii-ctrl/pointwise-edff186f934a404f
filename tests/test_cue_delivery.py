from radio_http import TransportUnavailable
from tests.support import RadioCase, sample


class CueDeliveryTests(RadioCase):
    def test_protected_recovery(self):
        edition = sample()
        edition['silence'] = [2]
        self.prepare(edition)
        self.assertEqual('accepted', self.recover()['status'])
        cue = self.call(self.desk, 'POST', '/cue', self.cue_request())
        self.assertEqual(('rejected', 'recovery_would_fail', None), (cue['status'], cue['reason'], cue['receipt']))
        for n in range(1, 6):
            self.step(n)
        self.assertEqual([2], [effect['block'] for effect in self.effects() if effect['kind'] == 'skipped'])
        self.assertEqual(1, self.recovery()['actual'])

    def test_lost_skip_then_cue(self):
        self.prepare()
        accepted = self.recover()
        self.step(1)
        old = {'expected_block': 2, 'skip_hint': {'block': 2, 'recovery_id': 'R'}}
        self.drop('POST', '/advance', 'after')
        with self.assertRaises(TransportUnavailable):
            self.step(2, self.link, **old)
        # Only the relay has the forwarded response. The successful block must be recovered by its number.
        self.drop('GET', '/cue-delivery', 'before')
        pending = self.call(self.desk, 'POST', '/cue', self.cue_request())
        self.assertEqual(('pending', None), (pending['status'], pending['receipt']))
        self.assertEqual(pending, self.call(self.desk, 'GET', '/cue', cue_id='C'))
        self.assertEqual(3, self.step(3)['effect']['block'])
        self.restart_desk()
        self.restart_player()
        replayed = self.step(2, **old)
        self.assertEqual(('skipped', 2, 'R'), (replayed['effect']['kind'], replayed['effect']['block'], replayed['effect']['recovery_id']))
        self.assertEqual('advance:A2', replayed['receipt'])
        self.assertEqual(replayed, self.call(self.player, 'GET', '/advance', request_id='A2'))
        rejected = self.call(self.desk, 'POST', '/cue/resume', {'cue_id': 'C'})
        self.assertEqual(('rejected', 'target_skipped', None), (rejected['status'], rejected['reason'], rejected['receipt']))
        self.assertEqual(rejected, self.call(self.desk, 'POST', '/cue', self.cue_request()))
        fourth = self.step(4)['effect']
        self.assertEqual(('output', ''), (fourth['kind'], fourth['parts'][0]['content']))
        self.step(5)
        self.assertEqual([1, 2, 3, 4, 5], [effect['block'] for effect in self.effects()])
        completed = self.recover()
        self.assertEqual(('completed', 1, accepted['receipt']), (completed['status'], completed['actual'], completed['receipt']))
        report = self.issue()
        self.assertEqual([(2, 'R')], [(row['block'], row['recovery']['recovery_id'])
                                      for row in report['timeline'] if row['recovery']])
        self.assertEqual('delay_recovery', report['timeline'][1]['effect']['reason'])

    def test_cue_moves_skip(self):
        self.prepare()
        accepted = self.recover()
        self.assertEqual([2], accepted['initial_blocks'])
        held = {'expected_block': 2, 'skip_hint': {'block': accepted['initial_blocks'][0], 'recovery_id': 'R'}}
        cue = self.call(self.desk, 'POST', '/cue', self.cue_request())
        self.assertEqual(('confirmed', 'cue:C'), (cue['status'], cue['receipt']))
        self.restart_player()
        self.step(1)
        effect = self.step(2, **held)['effect']
        self.assertEqual('output', effect['kind'])
        self.assertEqual({'kind': 'cue', 'content': '本段服务电话已更新', 'source_id': 'contact-script', 'cue_id': 'C'},
                         effect['parts'][1])
        self.assertEqual(('accepted', 0), (self.recovery()['status'], self.recovery()['actual']))
        self.step(3)
        self.assertEqual('skipped', self.step(4)['effect']['kind'])
        self.step(5)
        report = self.issue()
        self.restart_desk()
        self.assertEqual(cue, self.call(self.desk, 'POST', '/cue', self.cue_request()))
        self.assertEqual(report, self.issue())
        self.assertEqual([4], [row['block'] for row in report['timeline'] if row['effect']['kind'] == 'skipped'])
        self.assertEqual('R', report['timeline'][3]['recovery']['recovery_id'])
        self.assertEqual('contact-script', report['timeline'][1]['effect']['parts'][1]['source_id'])
        completed = self.recovery()
        self.assertEqual(('completed', 1, accepted['receipt']), (completed['status'], completed['actual'], completed['receipt']))
        altered = dict(self.cue_request(), content='different')
        self.assertEqual('cue_parameters_changed', self.call(self.desk, 'POST', '/cue', altered, code=409)['reason'])

    def test_partial_recovery(self):
        edition = sample()
        edition['blocks'].extend([
            {'block': 6, 'duration_ms': 1000, 'content': '', 'source_id': 'extra-gap'},
            {'block': 7, 'duration_ms': 1000, 'content': '交班', 'source_id': 'extra-close'},
        ])
        edition['silence'].append(6)
        edition['markers'][0]['block'] = 7
        self.prepare(edition, delay=2)
        self.assertEqual([2, 4], self.recover(quantity=2)['initial_blocks'])
        self.assertEqual('confirmed', self.call(self.desk, 'POST', '/cue', self.cue_request())['status'])
        self.assertEqual(0, self.recovery()['actual'])
        for n in range(1, 5):
            self.step(n)
        once = self.recovery()
        self.assertEqual(('partial', 1, None), (once['status'], once['actual'], once['completion_receipt']))
        self.step(4)
        self.assertEqual(once, self.recovery())
        self.step(5)
        self.step(6)
        done = self.recovery()
        self.assertEqual(('completed', 2), (done['status'], done['actual']))
        self.step(7)
        self.assertEqual([4, 6], [row['block'] for row in self.issue()['timeline'] if row['recovery']])

    def test_cue_reply_lost_after_acceptance(self):
        self.prepare()
        self.recover()
        self.drop('POST', '/cue-delivery', 'after')
        pending = self.call(self.desk, 'POST', '/cue', self.cue_request())
        self.assertEqual(('pending', None), (pending['status'], pending['receipt']))
        # The desk can be stopped entirely. The player already holds the exact accepted draft.
        self.desk_resources.close()
        self.step(1)
        second = self.step(2, skip_hint={'block': 2, 'recovery_id': 'R'})['effect']
        self.assertEqual(('output', 'contact-script'), (second['kind'], second['parts'][1]['source_id']))
        self.restart_player()
        self.restart_desk()
        result = self.call(self.desk, 'POST', '/cue/resume', {'cue_id': 'C'})
        self.assertEqual(('confirmed', 'cue:C'), (result['status'], result['receipt']))
        self.step(3)
        self.assertEqual('skipped', self.step(4)['effect']['kind'])

    def test_unsent_cue_can_resume_before_target(self):
        self.prepare()
        self.recover()
        self.drop('POST', '/cue-delivery', 'before')
        self.assertEqual('pending', self.call(self.desk, 'POST', '/cue', self.cue_request())['status'])
        self.assertEqual('unknown', self.call(self.player, 'GET', '/cue-delivery', code=404, cue_id='C')['status'])
        self.assertEqual(1, self.step(1)['effect']['block'])
        self.restart_desk()
        self.assertEqual('confirmed', self.call(self.desk, 'POST', '/cue/resume', {'cue_id': 'C'})['status'])
        self.assertEqual('contact-script', self.step(2)['effect']['parts'][1]['source_id'])
