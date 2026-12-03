"""Smoke test the documented multi-process swap_lab flow over real TCP processes."""
import json
import os
import signal
import subprocess
import sys
import tempfile
import time
from http.client import HTTPConnection
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def call(port, method, path, value=None, timeout=6):
    conn = HTTPConnection('127.0.0.1', port, timeout=timeout)
    try:
        if value is None:
            conn.request(method, path)
        else:
            conn.request(method, path, json.dumps(value), {'Content-Type': 'application/json'})
        response = conn.getresponse()
        return response.status, json.loads(response.read())
    finally:
        conn.close()


def wait_health(port):
    for _ in range(50):
        try:
            status, _ = call(port, 'GET', '/health')
            if status == 200:
                return
        except OSError:
            pass
        time.sleep(0.1)
    raise RuntimeError(f'service on {port} never became ready')


def main():
    workdir = tempfile.mkdtemp(prefix='classroom-process-smoke-')
    env_base = dict(os.environ, PYTHONPATH=str(ROOT))
    procs = []
    try:
        p_env = dict(env_base, CLASSROOM_SITE='P', CLASSROOM_PEER_SITE='Q',
                     CLASSROOM_PEER_URL='http://127.0.0.1:8402')
        q_env = dict(env_base, CLASSROOM_SITE='Q', CLASSROOM_PEER_SITE='P',
                     CLASSROOM_PEER_URL='http://127.0.0.1:8401')
        procs.append(subprocess.Popen(
            [sys.executable, '-B', 'swap_lab.py', 'serve', '--host', '127.0.0.1',
             '--port', '8401', '--db', str(Path(workdir) / 'P.sqlite')],
            cwd=ROOT, env=p_env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
        procs.append(subprocess.Popen(
            [sys.executable, '-B', 'swap_lab.py', 'serve', '--host', '127.0.0.1',
             '--port', '8402', '--db', str(Path(workdir) / 'Q.sqlite')],
            cwd=ROOT, env=q_env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
        wait_health(8401)
        wait_health(8402)

        seed = subprocess.run([sys.executable, '-B', 'swap_lab.py', 'seed',
                               '--p', '8401', '--q', '8402'],
                              cwd=ROOT, env=env_base, capture_output=True, text=True, timeout=60)
        if seed.returncode != 0:
            raise RuntimeError(f'seed failed: {seed.stderr}')
        fixture = json.loads(seed.stdout)
        assert set(fixture) == {'submission', 'other_at_Q'}
        submission = fixture['submission']
        assert submission['swap_id'] == 'swap-1'

        status, body = call(8401, 'POST', '/swaps', submission)
        assert status == 200, (status, body)
        assert body['status'] == 'finished'
        origins = {site: {desk: entry['site_id'] for desk, entry in frame.items()}
                   for site, frame in body['frames'].items()}
        assert origins == {'P': {'A': 'Q', 'B': 'P'}, 'Q': {'A': 'P', 'B': 'Q'}}, origins
        # Idempotent replay and cross-site query.
        assert call(8401, 'POST', '/swaps', submission) == (200, body)
        assert call(8402, 'GET', '/swaps/swap-1') == (200, body)
        # Normal finish gating on the real process.
        order_id = submission['members']['P']['order_id']
        status, gate = call(8401, 'POST', '/finish',
                            {'order_id': order_id,
                             'tickets': list(submission['members']['P']['tickets'].values())})
        assert status == 409 and gate['error'] == 'swap_order_used', (status, gate)
        # Unrelated Q order still finishes normally.
        other = fixture['other_at_Q']
        status, normal = call(8402, 'POST', '/finish',
                              {'order_id': other['order_id'],
                               'tickets': list(other['tickets'].values())})
        assert status == 200 and normal['status'] == 'finished', (status, normal)
        print('PROCESS SMOKE PASS', json.dumps(origins))
        return 0
    finally:
        for proc in procs:
            proc.send_signal(signal.SIGTERM)
        for proc in procs:
            proc.wait(timeout=5)


if __name__ == '__main__':
    raise SystemExit(main())
