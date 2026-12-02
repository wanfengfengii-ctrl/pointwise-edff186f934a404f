import json

from radio_http import BusinessError


def get_issued_report(db, report_id):
    row = db.execute('SELECT report FROM reports WHERE report_id = ?', (report_id,)).fetchone()
    return json.loads(row['report']) if row else None


def readback_report(db, report_id):
    report = get_issued_report(db, report_id)
    if report is None:
        raise BusinessError('report_unknown', 404)
    return report
