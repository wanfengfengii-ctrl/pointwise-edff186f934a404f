import argparse
from concurrent.futures import ThreadPoolExecutor, TimeoutError
import json
from threading import Event, Lock
from types import SimpleNamespace
import unittest

from radio_http import TransportUnavailable, endpoint, request_json, running
from tests.support import RadioCase, RelayHandler, sample


class HoldRelay(RelayHandler):
    def route(self, method, path, query, body):
        with self.server.lock:
            hold = self.server.hold
            if hold is not None and hold.selector == (method, path):
                self.server.hold = None
            else:
                hold = None
        reply = super().route(method, path, query, body)
        if hold is not None:
            hold.reply = reply
            hold.ready.set()
            if not hold.release.wait(2.5):
                self.close_connection = True
                return None
        return reply


class Rehearsal(RadioCase):
    selector = ("GET", "/evidence")

    def start_session(self, *, enabled=False, cutoff="end"):
        edition = sample()
        edition["markers"].extend([
            {"name": "opening", "block": 1}, {"name": "early", "block": 2},
            {"name": "deadline4", "block": 4},
        ])
        self.call(self.desk, "POST", "/edition", edition)
        opening = dict(session_id="S", edition_id=edition["edition_id"], initial_delay=2)
        if enabled:
            opening["credit_correction"] = True
        self.call(self.player, "POST", "/session", opening)
        self.assertEqual("accepted", self.recover(recovery_id="A", cutoff=cutoff)["status"])
        self.assertEqual("accepted", self.recover(recovery_id="B")["status"])
        self.step(1)
        second = self.step(2)
        self.assertEqual(("skipped", "A"), (second["effect"]["kind"], second["effect"]["recovery_id"]))
        return second

    def report_body(self, marker="early", report_id="H"):
        return dict(session_id="S", marker=marker, report_id=report_id)

    def correction_body(self):
        return dict(session_id="S", correction_id="CREDIT", request_id="A2", recovery_id="B")

    def read_session(self):
        return self.call(self.player, "GET", "/session", session_id="S")

    def physical_snapshot(self):
        session = self.read_session()
        return session["next_block"], session["remaining_delay"], self.effects()

    def read_correction(self, code=200):
        return self.call(self.desk, "GET", "/recovery-correction", code=code, correction_id="CREDIT")

    def hold_one_reply(self):
        hold = SimpleNamespace(selector=self.selector, ready=Event(), release=Event(), reply=None)
        self.relay_server.hold = hold
        self.relay_server.RequestHandlerClass = HoldRelay
        return hold

    def lose_client_reply(self, path, body):
        relay = endpoint(RelayHandler, None, 0, self.desk)
        relay.lock = Lock()
        relay.rules = {("POST", path): ["after"]}
        with running(relay) as url, self.assertRaises(TransportUnavailable):
            request_json(url, "POST", path, body)

    def check_credit(self, report, second, effective):
        row = report["timeline"][1]
        self.assertEqual(second["effect"], row["effect"])
        self.assertEqual(effective, row["recovery"]["recovery_id"])
        self.assertEqual([effective], [order["recovery_id"] for order in report["recoveries"]])
        if effective == "B":
            self.assertEqual("CREDIT", report["correction_id"])

    def baseline(self):
        second = self.start_session()
        hold = self.hold_one_reply()
        with ThreadPoolExecutor(max_workers=1) as pool:
            handover = pool.submit(self.call, self.desk, "POST", "/handover", self.report_body())
            try:
                self.assertTrue(hold.ready.wait(2), "未收到取证响应")
                self.assertEqual(3, hold.reply[1]["next_block"])
                self.step(3)
                fourth = self.step(4)["effect"]
            finally:
                hold.release.set()
            report = handover.result(4)
        self.check_credit(report, second, "A")
        self.assertEqual("B", fourth["recovery_id"])
        print("POINTWISE_SCENARIO " + json.dumps({
            "block2_original": second["effect"]["recovery_id"],
            "early_report_credit": report["timeline"][1]["recovery"]["recovery_id"],
            "block4_original": fourth["recovery_id"],
        }), flush=True)

    def correction_first(self):
        second = self.start_session(enabled=True)
        opening = self.report_body("opening", "H0")
        opening_report = self.call(self.desk, "POST", "/handover", opening)
        before = self.physical_snapshot()
        self.lose_client_reply("/recovery-correction", self.correction_body())
        self.assertEqual(before, self.physical_snapshot())
        for rid, status, actual in (("A", "accepted", 0), ("B", "completed", 1)):
            order = self.recovery(rid)
            self.assertEqual((status, actual), (order["status"], order["actual"]))
        report = self.call(self.desk, "POST", "/handover", self.report_body())
        self.check_credit(report, second, "B")
        self.restart_player()
        self.restart_desk()
        corrected = self.call(self.desk, "POST", "/recovery-correction", self.correction_body())
        self.assertEqual(("corrected", "A2", "A", "B"), (
            corrected["status"], corrected["request_id"], corrected["original_recovery_id"],
            corrected["effective_recovery_id"],
        ))
        self.assertEqual(corrected, self.read_correction())
        self.assertEqual(second, self.call(self.player, "GET", "/advance", request_id="A2"))
        self.assertEqual(second, self.step(2))
        self.call(self.desk, "POST", "/recovery-correction", dict(self.correction_body(), request_id="A1"), code=409)
        self.assertEqual(opening_report, self.call(self.desk, "GET", "/handover", report_id="H0"))
        self.assertEqual(report, self.call(self.desk, "GET", "/handover", report_id="H"))
        self.assertEqual("rejected", self.call(self.desk, "POST", "/cue", self.cue_request(4))["status"])
        self.desk_resources.close()
        self.step(3)
        fourth = self.step(4, skip_hint=dict(block=4, recovery_id="B"))["effect"]
        self.assertEqual(("skipped", "A", 0), (
            fourth["kind"], fourth["recovery_id"], self.read_session()["remaining_delay"],
        ))

    def sign_first(self):
        second = self.start_session(enabled=True)
        self.lose_client_reply("/handover", self.report_body())
        self.restart_desk()
        report = self.call(self.desk, "GET", "/handover", report_id="H")
        self.check_credit(report, second, "A")
        self.call(self.desk, "POST", "/recovery-correction", self.correction_body(), code=409)
        self.assertEqual(report, self.call(self.desk, "POST", "/handover", self.report_body()))
        self.assertEqual(1, self.recovery("A")["actual"])
        self.assertEqual(0, self.recovery("B")["actual"])

    def deadline_rejects(self):
        self.start_session(enabled=True, cutoff="deadline4")
        before = self.physical_snapshot(), self.recovery("A"), self.recovery("B")
        self.call(self.desk, "POST", "/recovery-correction", self.correction_body(), code=409)
        self.assertEqual(before, (self.physical_snapshot(), self.recovery("A"), self.recovery("B")))

    def disconnected(self):
        self.start_session(enabled=True)
        self.player_resources.close()
        self.call(self.desk, "POST", "/recovery-correction", self.correction_body(), code=202)
        self.restart_desk()
        self.assertEqual("pending", self.read_correction(code=202)["status"])
        self.restart_player()
        self.step(3)
        self.call(self.desk, "POST", "/recovery-correction", self.correction_body())
        self.assertEqual("A", self.step(4)["effect"]["recovery_id"])

    def overlap(self):
        second = self.start_session(enabled=True)
        handover_path = "/handover"
        correction_path = "/recovery-correction"
        hold = self.hold_one_reply()
        with ThreadPoolExecutor(max_workers=2) as pool:
            handover = pool.submit(request_json, self.desk, "POST", handover_path, self.report_body())
            try:
                self.assertTrue(hold.ready.wait(2), "未命中指定取证请求")
                correction = pool.submit(request_json, self.desk, "POST", correction_path, self.correction_body())
                try:
                    correction.result(timeout=0.5)
                except TimeoutError:
                    pass
            finally:
                hold.release.set()
            report_code, report = handover.result(4)
            correction_code, _ = correction.result(4)
        if correction_code == 202:
            correction_code, _ = request_json(self.desk, "POST", correction_path, self.correction_body())
        if report_code == 202:
            report_code, report = request_json(self.desk, "POST", handover_path, self.report_body())
        self.assertIn(correction_code, (200, 409))
        self.assertEqual(200, report_code, report)
        self.check_credit(report, second, "B" if correction_code == 200 else "A")

    def peer_loss(self):
        second = self.start_session(enabled=True)
        method, path = self.selector
        self.drop(method, path, "after")
        correction_path = "/recovery-correction"
        code, _ = request_json(self.desk, "POST", correction_path, self.correction_body())
        self.assertIn(code, (200, 202))
        with self.relay_server.lock:
            self.assertEqual([], self.relay_server.rules[(method, path)], "未扣掉指定回包")
        self.assertEqual((0, 1), (self.recovery("A")["actual"], self.recovery("B")["actual"]),
                         "所选回包须对应已成立的改归")
        self.restart_player()
        self.restart_desk()
        code, report = request_json(self.desk, "POST", "/handover", self.report_body())
        self.assertIn(code, (200, 202))
        if code == 200:
            self.check_credit(report, second, "B")
        self.call(self.desk, "POST", correction_path, self.correction_body())
        self.check_credit(self.call(self.desk, "POST", "/handover", self.report_body()), second, "B")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=("baseline", "feature", "overlap", "peer-loss"))
    parser.add_argument("--method", choices=("GET", "POST"))
    parser.add_argument("--path")
    args = parser.parse_args()
    if args.mode == "peer-loss" and not args.path:
        parser.error("peer-loss 需要指定承载生效回报的 --path")
    names = {
        "baseline": ("baseline",),
        "feature": ("correction_first", "sign_first", "deadline_rejects", "disconnected"),
        "overlap": ("overlap",),
        "peer-loss": ("peer_loss",),
    }[args.mode]
    cases = [Rehearsal(name) for name in names]
    if args.mode == "overlap":
        cases[0].selector = (args.method or "GET", args.path or "/evidence")
    elif args.mode == "peer-loss":
        cases[0].selector = (args.method or "POST", args.path)
    result = unittest.TextTestRunner(verbosity=2).run(unittest.TestSuite(cases))
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    raise SystemExit(main())
