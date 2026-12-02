from editorial.corrections import (
    correction_freshness_gate, initialize_corrections, read_correction_verdict, submit_correction,
)
from editorial.cues import resume_cue, submit_cue
from editorial.receipts import initialize_cue_receipts, read_cue_receipt
from handover.issue import initialize_reports, issue_handover
from handover.readback import readback_report
from programme.editions import freeze_edition, get_edition, initialize_editions
from radio_http import (
    BusinessError, JsonHandler, TransportUnavailable, endpoint, fields, request_json,
    serve_main, target_path, text, transaction,
)


def initialize_desk(path):
    with transaction(path, write=True) as db:
        initialize_editions(db)
        initialize_cue_receipts(db)
        initialize_reports(db)
        initialize_corrections(db)


class DeskHandler(JsonHandler):
    def fetch_evidence(self, session_id):
        code, value = request_json(self.server.peer, 'GET', target_path('/evidence', session_id=session_id))
        if code == 404:
            raise BusinessError('session_unknown', 404)
        if code != 200:
            raise TransportUnavailable()
        return value

    def route(self, method, path, query, body):
        db_path = self.server.db
        if method == 'POST':
            fields(query, ())
            if path == '/edition':
                with transaction(db_path, write=True) as db:
                    return freeze_edition(db, body).to_wire()
            if path == '/cue':
                return submit_cue(db_path, self.server.peer, body)
            if path == '/cue/resume':
                fields(body, ('cue_id',))
                return resume_cue(db_path, self.server.peer, text(body['cue_id'], 'invalid_cue_id'))
            if path == '/handover':
                return issue_handover(
                    db_path, body, self.fetch_evidence,
                    freshness_gate=lambda sid, evidence: correction_freshness_gate(db_path, sid, evidence),
                )
            if path == '/recovery-correction':
                return submit_correction(db_path, self.server.peer, self.fetch_evidence, body)
        if method == 'GET':
            with transaction(db_path) as db:
                if path == '/edition':
                    fields(query, ('edition_id',))
                    edition = get_edition(db, text(query['edition_id'], 'invalid_edition_id'))
                    if edition is None:
                        raise BusinessError('edition_unknown', 404)
                    return edition.to_wire()
                if path == '/cue':
                    fields(query, ('cue_id',))
                    return read_cue_receipt(db, text(query['cue_id'], 'invalid_cue_id')).to_wire()
                if path == '/handover':
                    fields(query, ('report_id',))
                    return readback_report(db, text(query['report_id'], 'invalid_report_id'))
                if path == '/recovery-correction':
                    fields(query, ('correction_id',))
                    return read_correction_verdict(db, text(query['correction_id'], 'invalid_correction_id'))
        raise BusinessError('route_unknown', 404)


def serve_desk(path, port=8761, peer='http://127.0.0.1:8762'):
    initialize_desk(path)
    return endpoint(DeskHandler, path, port, peer)


def main():
    serve_main(initialize_desk, serve_desk, 8761, 8762)


if __name__ == '__main__':
    main()
