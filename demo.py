import json
from pathlib import Path
from tempfile import TemporaryDirectory

from editorial.service import serve_desk
from playout.service import serve_playout
from radio_http import request_json, running, server_url, target_path


def call(base, method, path, body=None):
    code, result = request_json(base, method, path, body)
    if code != 200:
        raise RuntimeError((method, path, code, result))
    return result


def main():
    sample = Path(__file__).parent / 'samples' / 'evening.json'
    edition = json.loads(sample.read_text(encoding='utf-8'))
    cue = {'cue_id': 'C', 'session_id': 'evening', 'block': 2,
           'source_id': 'editorial-contact', 'content': '本段服务电话已更新'}
    recovery = {'session_id': 'evening', 'recovery_id': 'R', 'quantity': 1, 'cutoff': 'end'}
    with TemporaryDirectory() as directory:
        desk = serve_desk(Path(directory) / 'desk.sqlite', 0)
        player = serve_playout(Path(directory) / 'playout.sqlite', 0, server_url(desk))
        desk.peer = server_url(player)
        with running(desk) as desk_url, running(player) as player_url:
            call(desk_url, 'POST', '/edition', edition)
            call(player_url, 'POST', '/session', {'session_id': 'evening', 'edition_id': edition['edition_id'],
                                                  'initial_delay': 1})
            original = call(player_url, 'POST', '/recover', recovery)
            if (original['status'], original['initial_blocks'], original['actual']) != ('accepted', [2], 0):
                raise AssertionError(original)
            held = {'session_id': 'evening', 'request_id': 'A2', 'expected_block': 2,
                    'skip_hint': {'block': original['initial_blocks'][0], 'recovery_id': 'R'}}
            confirmed = call(desk_url, 'POST', '/cue', cue)
            effects = []
            for number in range(1, 6):
                payload = held if number == 2 else {'session_id': 'evening', 'request_id': f'A{number}'}
                effects.append(call(player_url, 'POST', '/advance', payload)['effect'])
            ledger = call(player_url, 'GET', target_path('/recover', session_id='evening', recovery_id='R'))
            report = call(desk_url, 'POST', '/handover', {'session_id': 'evening', 'report_id': 'night', 'marker': 'end'})
            expected = {'cue_status': 'confirmed', 'cue_source': 'editorial-contact',
                        'cue_text': '本段服务电话已更新', 'skipped': [4], 'actual': 1, 'ledger_status': 'completed'}
            actual = {'cue_status': confirmed['status'], 'cue_source': effects[1]['parts'][-1]['source_id'],
                      'cue_text': effects[1]['parts'][-1]['content'],
                      'skipped': [item['block'] for item in effects if item['kind'] == 'skipped'],
                      'actual': ledger['actual'], 'ledger_status': ledger['status']}
            downstream_expected = {'blocks': [1, 2, 3, 4, 5], 'cue_source': 'editorial-contact',
                                   'skip_provenance': [[4, 'delay_recovery', 'R']], 'report_status': 'issued'}
            downstream_actual = {'blocks': [row['block'] for row in report['timeline']],
                                 'cue_source': report['timeline'][1]['effect']['parts'][-1]['source_id'],
                                 'skip_provenance': [[row['block'], row['effect']['reason'], row['recovery']['recovery_id']]
                                                     for row in report['timeline'] if row['recovery']],
                                 'report_status': report['status']}
            if actual != expected or downstream_actual != downstream_expected:
                raise AssertionError({'expected': expected, 'actual': actual,
                                      'downstream_expected': downstream_expected, 'downstream_actual': downstream_actual})
            scenario = {
                'case_id': 'move_skip', 'input': {'edition': edition['edition_id'], 'silence': edition['silence'],
                                                 'cutoff_block': 5, 'recovery': recovery, 'cue': cue, 'held': held},
                'expected': expected, 'actual': actual, 'downstream_expected': downstream_expected,
                'downstream_actual': downstream_actual,
                'code_paths': ['playout/cue_delivery.py', 'monitor/admission.py', 'playout/position.py',
                               'monitor/recovery.py', 'handover/issue.py'],
                'oracle': '手算 5 之前仅 2、4 登记为空。2 承载口述后只可略过 4 一次。段末 5 也进入场记。',
            }
    print('POINTWISE_SCENARIO ' + json.dumps(scenario, ensure_ascii=False, sort_keys=True))


if __name__ == '__main__':
    main()
