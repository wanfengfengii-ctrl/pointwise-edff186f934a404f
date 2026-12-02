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


def report_references_orders(db, session_id, recovery_ids):
    """Return the first issued report id whose settlement basis uses any of the orders."""
    wanted = {recovery_id for recovery_id in recovery_ids if isinstance(recovery_id, str)}
    if not wanted:
        return None
    for row in db.execute('SELECT report_id, report FROM reports'):
        report = json.loads(row['report'])
        if report.get('session_id') != session_id:
            continue
        used = {order.get('recovery_id') for order in report.get('recoveries', [])}
        if used & wanted:
            return row['report_id']
    return None
