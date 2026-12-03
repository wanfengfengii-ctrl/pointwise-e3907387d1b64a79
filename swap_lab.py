"""Seed two classrooms through V1 and control the HTTP link during exercises."""
import argparse
import json
from http.client import HTTPConnection, HTTPException, RemoteDisconnected
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Lock

from demo import RunningServer, _call, _expect, load_sample
from issue.server import serve_staff
from press.server import serve_desk


HOST = "127.0.0.1"
CONTROL = "/__lab/fault"
MODES = ("drop-request", "drop-reply", "hold-request", "hold-reply")


def staff_call(port, path, value):
    connection = HTTPConnection(HOST, port, timeout=5)
    try:
        connection.request("POST", path, json.dumps(value), {"Content-Type": "application/json"})
        response = connection.getresponse()
        result = json.loads(response.read())
        if response.status != 200:
            raise RuntimeError(f"POST {path} returned {response.status}: {result}")
        return result
    finally:
        connection.close()


def prepare_member(root, site, port, request_id, choices):
    order = staff_call(port, "/orders", {"request_id": request_id, "exercise_id": "corner"})
    order_id = order["order_id"]
    tickets = {}
    for desk, option in zip(("A", "B"), choices):
        with RunningServer(serve_desk(root / f"{site}-{desk}.sqlite", desk)) as bench:
            _call(bench, "POST", "/intakes", {"desk": desk, "copy": order["copies"][desk]})
            tickets[desk] = _call(bench, "POST", "/placements", {
                "order_id": order_id, "option_id": option, "submission_id": f"press-{order_id}-{desk}",
            })
    return {"order_id": order_id, "tickets": tickets}


def seed(root, p, q, case):
    proof = load_sample()
    proof["strips"]["B"]["options"][1]["category"] = "narrow"
    staff_call(q, "/editions", load_sample())
    fixture = {"submission": {"swap_id": "swap-1", "members": {}}}
    for site, port in (("P", p), ("Q", q)):
        a = "left" if site == "P" else "right"
        b = "left" if site == "P" and case == "one-incompatible" else "right"
        frozen = staff_call(port, "/editions", proof)
        staff_call(port, "/sessions", {"session_id": site, "name": "Class " + site})
        staff_call(port, f"/sessions/{site}/desks", {"A": "First", "B": "Second"})
        staff_call(port, f"/sessions/{site}/exercises", {
            "exercise_id": "corner", "edition_id": frozen["edition_id"],
            "requirements": {"A": ["ordinary" if a == "left" else "reinforced"],
                             "B": ["standard" if b == "left" else "narrow"]},
        })
        fixture["submission"]["members"][site] = prepare_member(root, site, port, "exchange", (a, b))
        if site == "Q":
            fixture["other_at_Q"] = prepare_member(root, site, port, "control", (a, b))
    return fixture


class FaultPlan:
    def __init__(self):
        self.lock = Lock()
        self.armed = None
        self.hit = None
        self.release = None

    def arm(self, mode, skip):
        if mode not in MODES or type(skip) is not int or skip < 0:
            raise ValueError("Invalid mode or skip")
        with self.lock:
            if self.release is not None and not self.release.is_set():
                raise ValueError("Release the held traffic first")
            self.armed = (mode, skip)
            self.hit = None

    def status(self):
        with self.lock:
            return {"armed": self.armed, "hit": self.hit}

    def resume(self):
        with self.lock:
            if self.release is not None:
                self.release.set()

    def cut(self, stage, method, path):
        with self.lock:
            if self.armed is None:
                return False
            mode, skip = self.armed
            action, phase = mode.split("-")
            if phase != stage:
                return False
            if skip:
                self.armed = (mode, skip - 1)
                return False
            self.armed = None
            self.hit = {"mode": mode, "method": method, "path": path}
            if action == "drop":
                return True
            gate = self.release = Event()
        resumed = gate.wait(15)
        gate.set()
        return not resumed


class ProxyHandler(BaseHTTPRequestHandler):
    def respond(self, status, payload, content_type="application/json"):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def control(self, body):
        fault = self.server.fault
        try:
            if self.command == "POST":
                data = json.loads(body)
                if data == {"resume": True}:
                    fault.resume()
                else:
                    fault.arm(data["mode"], data.get("skip", 0))
            self.respond(200, json.dumps(fault.status()).encode())
        except (ValueError, KeyError, TypeError, AttributeError) as error:
            self.respond(400, json.dumps({"error": str(error)}).encode())

    def dispatch(self):
        body = self.rfile.read(int(self.headers.get("Content-Length", "0")))
        if self.path == CONTROL:
            self.control(body)
            return
        fault = self.server.fault
        if fault.cut("request", self.command, self.path):
            return
        upstream = HTTPConnection(HOST, self.server.upstream_port, timeout=4)
        try:
            upstream.request(self.command, self.path, body or None,
                             {"Content-Type": self.headers.get("Content-Type", "application/json")})
            response = upstream.getresponse()
            status = response.status
            content_type = response.getheader("Content-Type", "application/json")
            payload = response.read()
        except (OSError, HTTPException):
            self.respond(502, b"{\"error\":\"lab_upstream_unavailable\"}")
            return
        finally:
            upstream.close()
        if not fault.cut("reply", self.command, self.path):
            try:
                self.respond(status, payload, content_type)
            except (BrokenPipeError, ConnectionResetError):
                pass

    do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = dispatch

    def log_message(self, *_args):
        pass


def proxy(port, upstream_port):
    server = ThreadingHTTPServer((HOST, port), ProxyHandler)
    server.upstream_port = upstream_port
    server.fault = FaultPlan()
    return server


def finish_payload(member):
    return {"order_id": member["order_id"], "tickets": list(member["tickets"].values())}


def check():
    with TemporaryDirectory(prefix="classroom-swap-check-") as directory:
        root = Path(directory)
        with (RunningServer(serve_staff(root / "P.sqlite", 0)) as p,
              RunningServer(serve_staff(root / "Q.sqlite", 0)) as q):
            fixture = seed(root, p.server.server_port, q.server.server_port, "compatible")
            members = fixture["submission"]["members"]
            original_p = finish_payload(members["P"])
            original_q = finish_payload(members["Q"])
            mixed = {**original_p, "tickets": [members["Q"]["tickets"]["A"], members["P"]["tickets"]["B"]]}
            _expect(_call(p, "POST", "/finish", mixed, 409)["error"], "ticket_origin_mismatch")
            with RunningServer(proxy(0, q.server.server_port)) as relay:
                _call(relay, "POST", CONTROL, {"mode": "drop-reply"})
                try:
                    relay.request("POST", "/finish", original_q)
                except RemoteDisconnected:
                    pass
                else:
                    raise RuntimeError("The relay did not discard the finish response")
                _expect(_call(relay, "GET", CONTROL)["hit"],
                        {"mode": "drop-reply", "method": "POST", "path": "/finish"})
                frame_q = _call(q, "GET", "/finished/frame-" + original_q["order_id"])
            frame_p = _call(p, "POST", "/finish", original_p)
            _expect(frame_p["tickets"], members["P"]["tickets"])
            _expect(frame_q["tickets"], members["Q"]["tickets"])
            print(json.dumps({"P": frame_p, "Q": frame_q}, ensure_ascii=False))


def serve(args):
    if args.host != HOST:
        raise SystemExit("This service listens only on 127.0.0.1")
    from swaps.config import load_config
    config = load_config()
    with serve_staff(args.db, args.port, swap_config=config) as server:
        class ReadyHandler(server.RequestHandlerClass):
            def get(self, connection, parts, body):
                if parts == ("health",):
                    return {"ready": True}
                return super().get(connection, parts, body)
        server.RequestHandlerClass = ReadyHandler
        server.serve_forever()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest="action", required=True)
    start = modes.add_parser("serve")
    start.add_argument("--host", default=HOST)
    start.add_argument("--port", type=int, required=True)
    start.add_argument("--db", required=True)
    forward = modes.add_parser("proxy")
    forward.add_argument("--port", type=int, required=True)
    forward.add_argument("--upstream-port", type=int, required=True)
    create = modes.add_parser("seed")
    create.add_argument("--p", type=int, required=True)
    create.add_argument("--q", type=int, required=True)
    create.add_argument("--case", choices=("compatible", "one-incompatible"), default="compatible")
    modes.add_parser("check")
    args = parser.parse_args()
    if args.action == "serve":
        serve(args)
    elif args.action == "proxy":
        with proxy(args.port, args.upstream_port) as server:
            server.serve_forever()
    elif args.action == "seed":
        with TemporaryDirectory(prefix="classroom-swap-seed-") as directory:
            print(json.dumps(seed(Path(directory), args.p, args.q, args.case), ensure_ascii=False))
    else:
        check()


if __name__ == "__main__":
    main()
