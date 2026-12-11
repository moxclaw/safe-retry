"""Run: python -m unittest -v"""
import unittest

from safe_retry import NotSent, safe_send


class Destination:
    """A fake service with a listing that lags and a response that can get lost."""

    def __init__(self, lose_response=False, drop_write=False, lag=2.0, dedupe=False):
        self.lose_response, self.drop_write, self.lag, self.dedupe = lose_response, drop_write, lag, dedupe
        self.now = 0.0
        self.writes = []  # time each write was stored

    def send(self):
        if not self.drop_write and not (self.dedupe and self.writes):
            self.writes.append(self.now)
        if self.lose_response or self.drop_write:
            raise TimeoutError

    def find(self):
        return "post" if any(self.now - t >= self.lag for t in self.writes) else None

    def sleep(self, seconds):
        self.now += seconds


def run(d, **kw):
    kw.setdefault("lag", d.lag)
    return safe_send(d.send, d.find, sleep=d.sleep, **kw)


class SafeSendTest(unittest.TestCase):
    def test_lost_response_is_not_resent(self):
        d = Destination(lose_response=True)
        r = run(d, idempotent=False)
        self.assertEqual((r.status, r.sends, len(d.writes)), ("landed", 1, 1))

    def test_slow_listing_is_not_read_as_absent(self):
        d = Destination(lose_response=True, lag=10)
        self.assertEqual(run(d, idempotent=True).sends, 1)

    def test_dropped_write_without_a_safe_repeat_stays_unresolved(self):
        d = Destination(drop_write=True)
        r = run(d)
        self.assertEqual((r.status, r.sends), ("unresolved", 1))

    def test_dropped_write_with_a_safe_repeat_is_retried_then_given_up(self):
        r = run(Destination(drop_write=True), idempotent=True)
        self.assertEqual((r.status, r.sends), ("unresolved", 2))

    def test_unknown_lag_never_resends(self):
        d = Destination(lose_response=True)
        r = run(d, lag=None, idempotent=True)
        self.assertEqual((r.status, r.sends, len(d.writes)), ("unresolved", 1, 1))

    def test_success_response_without_a_visible_write_is_not_landed(self):
        d = Destination()
        d.send = lambda: None  # answers fine, stores nothing
        self.assertEqual(run(d).status, "unresolved")

    def test_failed_read_back_is_unresolved_not_absent(self):
        d = Destination(lose_response=True)

        def broken():
            raise ConnectionError

        d.find = broken
        r = run(d, idempotent=True, already_sent=True)
        self.assertEqual((r.status, r.sends), ("unresolved", 0))

    def test_already_sent_and_landed_is_never_sent_again(self):
        d = Destination()
        d.send()
        r = run(d, already_sent=True)
        self.assertEqual((r.status, r.sends, len(d.writes)), ("landed", 0, 1))

    def test_already_sent_but_not_yet_visible_is_not_sent_again(self):
        d = Destination(lag=10)
        d.send()
        r = run(d, already_sent=True, idempotent=True)
        self.assertEqual((r.sends, len(d.writes)), (0, 1))

    def test_a_visible_write_is_found_before_anything_is_sent(self):
        d = Destination(lag=0)
        d.send()
        self.assertEqual((run(d).sends, len(d.writes)), (0, 1))

    def test_a_safe_repeat_that_works_lands_once(self):
        d = Destination(dedupe=True)
        real, calls = d.send, []

        def first_one_is_dropped():
            calls.append(1)
            if len(calls) == 1:
                raise TimeoutError
            real()

        d.send = first_one_is_dropped
        r = run(d, idempotent=True)
        self.assertEqual((r.status, r.sends, len(d.writes)), ("landed", 2, 1))

    def test_refusal_of_a_repeat_does_not_claim_nothing_was_written(self):
        calls = []

        def send():
            calls.append(1)
            raise TimeoutError if len(calls) == 1 else NotSent("rate limit")

        r = safe_send(send, lambda: None, lag=0, idempotent=True)
        self.assertEqual((r.status, r.sends), ("unresolved", 2))

    def test_false_or_empty_from_find_is_not_landed(self):
        for nothing in (None, False, [], {}):
            self.assertEqual(safe_send(lambda: None, lambda: nothing, lag=0).status, "unresolved")

    def test_a_failed_second_read_is_unresolved(self):
        reads = []

        def find():
            reads.append(1)
            if len(reads) == 3:  # before the send, right after it, then after the lag
                raise ConnectionError
            return None

        r = safe_send(lambda: None, find, lag=0, idempotent=True)
        self.assertEqual((r.status, r.sends), ("unresolved", 1))

    def test_zero_max_sends_is_refused(self):
        with self.assertRaises(ValueError):
            safe_send(self.fail, lambda: None, lag=0, max_sends=0)

    def test_a_refused_write_reaches_the_caller(self):
        def refused():
            raise NotSent("too long")

        with self.assertRaises(NotSent):
            safe_send(refused, lambda: None, lag=0)


if __name__ == "__main__":
    unittest.main()
