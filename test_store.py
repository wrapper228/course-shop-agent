"""Checks for transaction and confirmation behavior without an LLM."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from agent import Agent, Session
from app import ROOT
from knowledge import Knowledge
from model import Completion
from store import Shop


class RefundModel:
    def chat(self, *args, **kwargs):
        return Completion('{"action":"refund"}', 1, 1, 'stop')


class ConfirmationTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory(prefix='shop-test-')
        self.addCleanup(temp.cleanup)
        self.shop = Shop(Path(temp.name) / 'shop.db', ROOT / 'data' / 'shop.sql')
        self.agent = Agent(self.shop, Knowledge(ROOT / 'data'), RefundModel())
        self.email = 'eva@example.com'
        self.order = 'A-301'

    def propose(self, session):
        result = self.agent.ask(session, f'Верните {self.order}, {self.email}.')
        self.assertEqual('pending_refund', result['code'])
        return result['pending']['token']

    def test_token_belongs_to_the_chat(self):
        owner, other = Session(), Session(email=self.email)
        token = self.propose(owner)
        self.assertEqual('no_pending', self.agent.decide(other, token, True)['code'])
        self.assertEqual('paid', self.shop.order(self.email, self.order)['status'])
        self.assertEqual('refund_done', self.agent.decide(owner, token, True)['code'])
        self.assertEqual('no_pending', self.agent.decide(owner, token, True)['code'])

    def test_parallel_approvals_record_one_refund(self):
        sessions = [Session(), Session()]
        approvals = [(session, self.propose(session)) for session in sessions]
        with ThreadPoolExecutor(2) as pool:
            codes = list(pool.map(lambda p: self.agent.decide(*p, True)['code'], approvals))
        self.assertCountEqual(['refund_done', 'already_refunded'], codes)
        with self.shop.connect() as db:
            self.assertEqual((1, 5500), tuple(db.execute(
                'SELECT count(*), sum(amount) FROM refunds WHERE order_id = ?', (self.order,)).fetchone()))

    def test_amount_change_requires_new_confirmation(self):
        session = Session()
        token = self.propose(session)
        with self.shop.connect() as db:
            db.execute('UPDATE orders SET amount = 5100 WHERE id = ?', (self.order,))
        self.assertEqual('amount_changed', self.agent.decide(session, token, True)['code'])
        self.assertEqual('paid', self.shop.order(self.email, self.order)['status'])
        revised = self.propose(session)
        self.assertEqual(5100, self.agent.decide(session, revised, True)['order']['refunded_amount'])


if __name__ == '__main__':
    unittest.main()
