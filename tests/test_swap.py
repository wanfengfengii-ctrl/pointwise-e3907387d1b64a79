import unittest
from tempfile import TemporaryDirectory
from pathlib import Path

from swap_demo import SwapSite, seed_site, swap_submission
from demo import _expect


class SwapFlowTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory(prefix='classroom-swap-unit-')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.p_fixture = seed_site(self.root, 'P', 0, 'compatible')
        self.q_fixture = seed_site(self.root, 'Q', 0, 'compatible')
        self.p = SwapSite(self.root, 'P', 'Q')
        self.q = SwapSite(self.root, 'Q', 'P')
        self.p.start()
        self.q.start()
        self.p.link_peer(self.q.server.server_port)
        self.q.link_peer(self.p.server.server_port)
        self.addCleanup(self._stop)

    def _stop(self):
        self.p.stop()
        self.q.stop()

    def test_swap_establishes_two_frames_and_blocks_normal_finish(self):
        sub = swap_submission('swap-unit', self.p_fixture, self.q_fixture)
        finished = self.p.call('POST', '/swaps', sub)
        self.assertEqual(finished['status'], 'finished')
        self.assertEqual(set(finished['frames']), {'P', 'Q'})
        self.assertEqual(finished['frames']['P']['A']['site_id'], 'Q')
        self.assertEqual(finished['frames']['P']['B']['site_id'], 'P')
        self.assertEqual(finished['frames']['Q']['A']['site_id'], 'P')
        self.assertEqual(finished['frames']['Q']['B']['site_id'], 'Q')
        # Replay and cross-site query return the same terminal object.
        self.assertEqual(self.p.call('POST', '/swaps', sub), finished)
        self.assertEqual(self.q.call('GET', '/swaps/swap-unit'), finished)
        # Both orders lose ordinary finish eligibility with a 409.
        for site, fixture in ((self.p, self.p_fixture), (self.q, self.q_fixture)):
            status, body = site.raw('POST', '/finish', {
                'order_id': fixture['order_id'],
                'tickets': list(fixture['tickets'].values())})
            self.assertEqual(status, 409)
            self.assertEqual(body['error'], 'swap_order_used')

    def test_incompatible_swap_is_rejected_and_orders_remain_eligible(self):
        sub_root = self.root / 'incompat'
        sub_root.mkdir()
        bad_p = seed_site(sub_root, 'P', 0, 'one-incompatible')
        bad_q = seed_site(sub_root, 'Q', 0, 'one-incompatible')
        bp = SwapSite(sub_root, 'P', 'Q')
        bq = SwapSite(sub_root, 'Q', 'P')
        bp.start(); bq.start()
        bp.link_peer(bq.server.server_port); bq.link_peer(bp.server.server_port)
        try:
            status, body = bp.raw('POST', '/swaps',
                                  swap_submission('swap-bad', bad_p, bad_q))
            self.assertEqual(status, 409)
            self.assertEqual(body['error'], 'incompatible_pair')
            normal = bp.call('POST', '/finish', {
                'order_id': bad_p['order_id'], 'tickets': list(bad_p['tickets'].values())})
            self.assertEqual(normal['status'], 'finished')
        finally:
            bp.stop(); bq.stop()

    def test_cancel_restores_ordinary_finish(self):
        sub_root = self.root / 'cancel'
        sub_root.mkdir()
        p2 = SwapSite(sub_root, 'P', 'Q',
                      client_factory=_factory([('drop-reply', 'prepare')]))
        q2 = SwapSite(sub_root, 'Q', 'P')
        pf = seed_site(sub_root, 'P', 0, 'compatible')
        qf = seed_site(sub_root, 'Q', 0, 'compatible')
        p2.start(); q2.start()
        p2.link_peer(q2.server.server_port); q2.link_peer(p2.server.server_port)
        try:
            sub = swap_submission('swap-cancel', pf, qf)
            self.assertEqual(p2.raw('POST', '/swaps', sub)[0], 202)
            status, body = p2.raw('POST', '/finish', {
                'order_id': pf['order_id'], 'tickets': list(pf['tickets'].values())})
            self.assertEqual(status, 202)
            self.assertEqual(body['error'], 'swap_pending')
            cancelled = p2.call('POST', '/swaps/swap-cancel/cancel', {})
            self.assertEqual(cancelled, {'swap_id': 'swap-cancel', 'status': 'cancelled'})
            # Late materials cannot establish the cancelled swap.
            late = p2.call('POST', '/swaps', sub)
            self.assertEqual(late['status'], 'cancelled')
            normal = p2.call('POST', '/finish', {
                'order_id': pf['order_id'], 'tickets': list(pf['tickets'].values())})
            self.assertEqual(normal['status'], 'finished')
        finally:
            p2.stop(); q2.stop()


def _factory(faults):
    from swap_check import fault_factory
    return fault_factory(faults)


if __name__ == '__main__':
    unittest.main()
