from radio_http import request_json
from tests.support import RadioCase, sample


class CorrectionTests(RadioCase):
    def edition_with_markers(self, cutoff_a='end'):
        edition = sample()
        edition['markers'].extend([
            {'name': 'opening', 'block': 1},
            {'name': 'early', 'block': 2},
            {'name': 'deadline4', 'block': 4},
        ])
        self.call(self.desk, 'POST', '/edition', edition)
        return edition

    def open_correction_session(self, *, cutoff_a='end', enabled=True):
        edition = self.edition_with_markers()
        opening = {'session_id': 'S', 'edition_id': edition['edition_id'], 'initial_delay': 2}
        if enabled:
            opening['credit_correction'] = True
        self.call(self.player, 'POST', '/session', opening)
        self.assertEqual('accepted', self.recover(recovery_id='A', cutoff=cutoff_a)['status'])
        self.assertEqual('accepted', self.recover(recovery_id='B')['status'])
        self.step(1)
        second = self.step(2)
        self.assertEqual(('skipped', 'A'), (second['effect']['kind'], second['effect']['recovery_id']))
        return second

    def correction_body(self, request_id='A2', correction_id='CREDIT'):
        return {'correction_id': correction_id, 'session_id': 'S',
                'request_id': request_id, 'recovery_id': 'B'}

    def test_opening_flag_is_strict_and_replay_bound(self):
        edition = sample()
        self.call(self.desk, 'POST', '/edition', edition)
        opening = {'session_id': 'S', 'edition_id': edition['edition_id'],
                   'initial_delay': 1, 'credit_correction': True}
        view = self.call(self.player, 'POST', '/session', opening)
        self.assertTrue(view['credit_correction'])
        self.assertEqual(view, self.call(self.player, 'POST', '/session', opening))
        changed = dict(opening, credit_correction=False)
        error = self.call(self.player, 'POST', '/session', changed, code=409)
        self.assertEqual('session_parameters_changed', error['reason'])
        bad = dict(opening, credit_correction='yes')
        invalid = self.call(self.player, 'POST', '/session', bad, code=400)
        self.assertEqual('invalid_credit_correction', invalid['reason'])

    def test_correction_reattributes_ledger_and_new_report(self):
        second = self.open_correction_session()
        corrected = self.call(self.desk, 'POST', '/recovery-correction', self.correction_body())
        self.assertEqual({
            'status': 'corrected', 'correction_id': 'CREDIT', 'session_id': 'S',
            'request_id': 'A2', 'original_recovery_id': 'A', 'effective_recovery_id': 'B',
        }, corrected)
        self.assertEqual(corrected, self.call(self.desk, 'GET', '/recovery-correction', correction_id='CREDIT'))
        self.assertEqual(('accepted', 0), (self.recovery('A')['status'], self.recovery('A')['actual']))
        self.assertEqual(('completed', 1), (self.recovery('B')['status'], self.recovery('B')['actual']))
        session = self.call(self.player, 'GET', '/session', session_id='S')
        self.assertEqual((3, 1), (session['next_block'], session['remaining_delay']))
        # Original advance first receipt and replay stay untouched.
        self.assertEqual(second, self.call(self.player, 'GET', '/advance', request_id='A2'))
        self.assertEqual(second, self.step(2))
        # Same correction id and parameters reclaim the same verdict.
        self.assertEqual(corrected, self.call(self.desk, 'POST', '/recovery-correction', self.correction_body()))
        # Bound correction id with changed parameters conflicts.
        self.call(self.desk, 'POST', '/recovery-correction',
                  self.correction_body(request_id='A1'), code=409)
        # Unknown correction id is 404 and the query never continues work.
        self.call(self.desk, 'GET', '/recovery-correction', code=404, correction_id='MISSING')

        report = self.call(self.desk, 'POST', '/handover',
                           {'session_id': 'S', 'report_id': 'H', 'marker': 'early'})
        self.assertEqual('CREDIT', report['correction_id'])
        row = report['timeline'][1]
        self.assertEqual(second['effect'], row['effect'])
        self.assertEqual('A', row['effect']['recovery_id'])
        self.assertEqual('B', row['recovery']['recovery_id'])
        self.assertEqual(['B'], [order['recovery_id'] for order in report['recoveries']])
        self.assertEqual(report, self.call(self.desk, 'GET', '/handover', report_id='H'))

        # Only block 4 remains for A's debt; a cue occupying it must be refused.
        cue = self.call(self.desk, 'POST', '/cue', self.cue_request(4))
        self.assertEqual(('rejected', 'recovery_would_fail'), (cue['status'], cue['reason']))
        self.step(3)
        fourth = self.step(4, skip_hint={'block': 4, 'recovery_id': 'B'})['effect']
        self.assertEqual(('skipped', 'A'), (fourth['kind'], fourth['recovery_id']))
        self.assertEqual(0, self.call(self.player, 'GET', '/session', session_id='S')['remaining_delay'])

    def test_signed_report_referencing_either_order_locks_correction(self):
        self.open_correction_session()
        report = self.call(self.desk, 'POST', '/handover',
                           {'session_id': 'S', 'report_id': 'H', 'marker': 'early'})
        self.assertEqual('A', report['timeline'][1]['recovery']['recovery_id'])
        error = self.call(self.desk, 'POST', '/recovery-correction', self.correction_body(), code=409)
        self.assertEqual('correction_locked_by_handover', error['reason'])
        self.assertEqual(1, self.recovery('A')['actual'])
        self.assertEqual(0, self.recovery('B')['actual'])
        self.assertEqual(report, self.call(self.desk, 'POST', '/handover',
                                           {'session_id': 'S', 'report_id': 'H', 'marker': 'early'}))

    def test_correction_rejected_when_original_order_cutoff_strands_it(self):
        self.open_correction_session(cutoff_a='deadline4')
        before = (self.call(self.player, 'GET', '/session', session_id='S'),
                  self.recovery('A'), self.recovery('B'))
        error = self.call(self.desk, 'POST', '/recovery-correction', self.correction_body(), code=409)
        self.assertEqual('correction_no_feasible_plan', error['reason'])
        after = (self.call(self.player, 'GET', '/session', session_id='S'),
                 self.recovery('A'), self.recovery('B'))
        self.assertEqual(before, after)

    def test_pending_correction_resumes_with_original_parameters(self):
        self.open_correction_session()
        self.player_resources.close()
        code, pending = request_json(self.desk, 'POST', '/recovery-correction', self.correction_body())
        self.assertEqual(202, code)
        self.assertEqual('pending', pending['status'])
        self.assertEqual('pending', self.call(
            self.desk, 'GET', '/recovery-correction', code=202, correction_id='CREDIT')['status'])
        self.restart_desk()
        self.assertEqual('pending', self.call(
            self.desk, 'GET', '/recovery-correction', code=202, correction_id='CREDIT')['status'])
        self.restart_player()
        self.step(3)
        corrected = self.call(self.desk, 'POST', '/recovery-correction', self.correction_body())
        self.assertEqual('corrected', corrected['status'])
        self.assertEqual('A', self.step(4)['effect']['recovery_id'])

    def test_lost_apply_reply_is_reclaimed_once_and_old_evidence_stays_unusable(self):
        self.open_correction_session()
        self.drop('POST', '/recovery-correction', 'after')
        code, body = request_json(self.desk, 'POST', '/recovery-correction', self.correction_body())
        self.assertIn(code, (200, 202))
        with self.relay_server.lock:
            self.assertEqual([], self.relay_server.rules[('POST', '/recovery-correction')])
        self.assertEqual((0, 1), (self.recovery('A')['actual'], self.recovery('B')['actual']))
        self.restart_player()
        self.restart_desk()
        report = self.call(self.desk, 'POST', '/handover',
                           {'session_id': 'S', 'report_id': 'H', 'marker': 'early'})
        self.assertEqual('B', report['timeline'][1]['recovery']['recovery_id'])
        self.assertEqual('CREDIT', report['correction_id'])
        # The lost verdict is reclaimed with the same parameters, not applied twice.
        corrected = self.call(self.desk, 'POST', '/recovery-correction', self.correction_body())
        self.assertEqual('corrected', corrected['status'])
        replay = self.call(self.desk, 'POST', '/handover',
                           {'session_id': 'S', 'report_id': 'H', 'marker': 'early'})
        self.assertEqual(report, replay)
        self.assertEqual((0, 1), (self.recovery('A')['actual'], self.recovery('B')['actual']))

    def test_full_end_report_after_correction_settles_both_orders(self):
        second = self.open_correction_session()
        self.call(self.desk, 'POST', '/recovery-correction', self.correction_body())
        self.step(3)
        fourth = self.step(4)['effect']
        self.assertEqual(('skipped', 'A'), (fourth['kind'], fourth['recovery_id']))
        self.assertEqual('output', self.step(5)['effect']['kind'])
        self.assertEqual((1, 1), (self.recovery('A')['actual'], self.recovery('B')['actual']))
        report = self.call(self.desk, 'POST', '/handover',
                           {'session_id': 'S', 'report_id': 'HEnd', 'marker': 'end'})
        self.assertEqual('CREDIT', report['correction_id'])
        self.assertEqual(['A', 'B'], [order['recovery_id'] for order in report['recoveries']])
        block2 = report['timeline'][1]
        block4 = report['timeline'][3]
        self.assertEqual(second['effect'], block2['effect'])
        self.assertEqual('A', block2['effect']['recovery_id'])
        self.assertEqual('B', block2['recovery']['recovery_id'])
        self.assertEqual('A', block4['effect']['recovery_id'])
        self.assertEqual('A', block4['recovery']['recovery_id'])

    def test_correction_field_validation_and_unknown_references(self):
        self.open_correction_session()
        malformed = dict(self.correction_body(), correction_id='')
        self.call(self.desk, 'POST', '/recovery-correction', malformed, code=400)
        missing = {'correction_id': 'CREDIT', 'session_id': 'S', 'request_id': 'A2'}
        self.call(self.desk, 'POST', '/recovery-correction', missing, code=400)
        extra = dict(self.correction_body(), unexpected=1)
        self.call(self.desk, 'POST', '/recovery-correction', extra, code=400)
        unknown_session = dict(self.correction_body(correction_id='C-GHOST'), session_id='GHOST')
        self.call(self.desk, 'POST', '/recovery-correction', unknown_session, code=404)
        unknown_order = dict(self.correction_body(correction_id='C-ORDER'), recovery_id='Z')
        self.call(self.desk, 'POST', '/recovery-correction', unknown_order, code=404)
        unknown_request = dict(self.correction_body(correction_id='C-REQ'), request_id='A9')
        self.call(self.desk, 'POST', '/recovery-correction', unknown_request, code=404)

    def test_correction_disabled_for_plain_session(self):
        edition = sample()
        self.call(self.desk, 'POST', '/edition', edition)
        self.call(self.player, 'POST', '/session',
                  {'session_id': 'S', 'edition_id': edition['edition_id'], 'initial_delay': 2})
        self.assertEqual('accepted', self.recover(recovery_id='A')['status'])
        self.assertEqual('accepted', self.recover(recovery_id='B')['status'])
        self.step(1)
        self.step(2)
        error = self.call(self.desk, 'POST', '/recovery-correction', self.correction_body(), code=409)
        self.assertEqual('credit_correction_disabled', error['reason'])
        self.assertEqual(1, self.recovery('A')['actual'])
        self.assertEqual(0, self.recovery('B')['actual'])