from tests.support import RadioCase, sample


class PlayoutTests(RadioCase):
    def test_plain_playout(self):
        self.prepare(delay=0)
        results = [self.step(n)['effect'] for n in range(1, 6)]
        self.assertEqual([1, 2, 3, 4, 5], [effect['block'] for effect in results])
        self.assertEqual(['output'] * 5, [effect['kind'] for effect in results])
        self.assertEqual(['v1-opening', 'v1-pause-a', 'v1-library', 'v1-pause-b', 'v1-close'],
                         [effect['parts'][0]['source_id'] for effect in results])
        self.assertEqual('周六开放阅览室', results[2]['parts'][0]['content'])
        self.assertEqual(results, self.effects())
        end = self.step(6)
        self.assertEqual(('ended', None, None), (end['status'], end['effect'], end['receipt']))
        self.assertEqual(end, self.step(6))

    def test_advance_replay(self):
        self.prepare()
        first = self.step(1)
        self.assertEqual(first, self.step(1))
        self.assertEqual(first, self.call(self.player, 'GET', '/advance', request_id='A1'))
        error = self.call(self.player, 'POST', '/advance', self.advance_request(1, expected_block=1), code=409)
        self.assertEqual('advance_parameters_changed', error['reason'])
        self.assertEqual([1], [effect['block'] for effect in self.effects()])
        self.assertEqual(2, self.step(2)['effect']['block'])

    def test_recovery_shortfall(self):
        edition = sample()
        edition['silence'] = [2]
        self.prepare(edition, delay=2)
        rejected = self.recover(quantity=2)
        self.assertEqual(('rejected', 'insufficient_silence', 0, None),
                         (rejected['status'], rejected['reason'], rejected['actual'], rejected['receipt']))
        self.assertEqual(rejected, self.recover(quantity=2))
        self.assertEqual(['output'] * 5, [self.step(n)['effect']['kind'] for n in range(1, 6)])
        self.assertEqual(2, self.call(self.player, 'GET', '/session', session_id='S')['remaining_delay'])

    def test_cutoff_block_excluded(self):
        edition = sample()
        edition['blocks'][4]['content'] = ''
        edition['silence'] = [2, 5]
        self.prepare(edition, delay=2)
        self.assertEqual('insufficient_silence', self.recover(quantity=2)['reason'])
        self.assertEqual(['output'] * 5, [self.step(n)['effect']['kind'] for n in range(1, 6)])
        self.assertEqual(0, self.recovery()['actual'])

    def test_recovery_commitments_share_supply_and_delay(self):
        edition = sample()
        edition['markers'].append({'name': 'early', 'block': 4})
        self.prepare(edition, delay=2)
        self.assertEqual([2], self.recover(recovery_id='late')['initial_blocks'])
        self.assertEqual([2], self.recover(cutoff='early', recovery_id='early')['initial_blocks'])
        self.assertEqual('insufficient_delay', self.recover(recovery_id='extra')['reason'])
        self.step(1)
        # The old hint for the later order would consume the only block before the early cut.
        second = self.step(2, skip_hint={'block': 2, 'recovery_id': 'late'})['effect']
        self.assertEqual(('skipped', 'early'), (second['kind'], second['recovery_id']))
        self.step(3)
        fourth = self.step(4)['effect']
        self.assertEqual(('skipped', 'late'), (fourth['kind'], fourth['recovery_id']))
        self.assertEqual(1, self.recovery('late')['actual'])
        self.assertEqual(1, self.recovery('early')['actual'])
        self.assertEqual('output', self.step(5)['effect']['kind'])

    def test_recovery_without_cue_stops_after_actual_skip(self):
        self.prepare()
        accepted = self.recover()
        self.assertEqual(('accepted', 0, None), (accepted['status'], accepted['actual'], accepted['completion_receipt']))
        results = [self.step(n)['effect'] for n in range(1, 6)]
        self.assertEqual(['output', 'skipped', 'output', 'output', 'output'], [item['kind'] for item in results])
        completed = self.recovery()
        self.assertEqual(('completed', 1, 'recovery-complete:R'),
                         (completed['status'], completed['actual'], completed['completion_receipt']))
        self.assertEqual(accepted['receipt'], completed['receipt'])
