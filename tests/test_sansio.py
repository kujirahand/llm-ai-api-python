"""Direct tests for the sans-I/O core (`_sansio`): retry machine and recorders.

These exercise the shared state machines without any HTTP I/O, which is the
point of the #137 split: the sync and async shells both delegate to them.
"""

import unittest

from llm_ai_api import _sansio
from llm_ai_api.types import ChatChunk, SSEEvent


class RetryMachineTest(unittest.TestCase):
    def machine(self, max_retries=2):
        # Deterministic delay: retry-after is honoured, otherwise no jitter.
        return _sansio.RetryMachine(
            max_retries, 60.0, delay_fn=lambda attempt, after: _sansio.retry_delay(
                attempt, after, 60.0, rand=lambda: 0.5
            )
        )

    def test_status_retry_until_budget_runs_out(self):
        m = self.machine()
        d1 = m.on_status(500, None, None)
        self.assertIsNotNone(d1)
        self.assertEqual((d1.attempt, d1.reason), (0, "status"))
        d2 = m.on_status(429, None, "3")
        self.assertIsNotNone(d2)
        self.assertEqual(d2.delay, 3.0)
        self.assertIsNone(m.on_status(500, None, None))  # budget exhausted

    def test_status_not_retryable(self):
        m = self.machine()
        self.assertIsNone(m.on_status(400, None, None))
        self.assertEqual(m.attempt, 0)  # a non-retry does not consume the budget

    def test_status_and_transport_share_one_budget(self):
        m = self.machine(max_retries=2)
        self.assertIsNotNone(m.on_status(500, None, None))
        self.assertIsNotNone(m.on_transport_error(True, "connect"))
        self.assertIsNone(m.on_status(500, None, None))
        self.assertIsNone(m.on_transport_error(True, "connect"))

    def test_transport_retry_uses_given_reason(self):
        m = self.machine()
        self.assertIsNone(m.on_transport_error(False, "read"))
        d = m.on_transport_error(True, "connect")
        self.assertIsNotNone(d)
        self.assertEqual(d.reason, "connect")

    def test_retry_delay_backoff_and_cap(self):
        # rand()=0.5 gives a jitter factor of exactly 1.0.
        self.assertEqual(_sansio.retry_delay(0, None, 60.0, rand=lambda: 0.5), 0.5)
        self.assertEqual(_sansio.retry_delay(1, None, 60.0, rand=lambda: 0.5), 1.0)
        self.assertEqual(_sansio.retry_delay(10, None, 60.0, rand=lambda: 0.5), 8.0)
        self.assertEqual(_sansio.retry_delay(0, "120", 60.0, rand=lambda: 0.5), 60.0)
        self.assertIsNone(_sansio._retry_after_delay("not-a-date", 60.0))


class StreamRecorderTest(unittest.TestCase):
    def test_finish_only_after_terminal_event(self):
        r = _sansio.StreamRecorder(limit=1000)
        self.assertFalse(r.observe(SSEEvent(None, "data")))
        self.assertIsNone(r.finish(0.0, "req", 0))
        self.assertTrue(r.observe(SSEEvent(None, "[DONE]")))
        stored = r.finish(0.0, "req", 2)
        self.assertIsNotNone(stored)
        self.assertEqual([e["data"] for e in stored.raw["events"]], ["data", "[DONE]"])
        self.assertEqual((stored.request_id, stored.retries), ("req", 2))

    def test_overflow_drops_everything_and_never_finishes(self):
        r = _sansio.StreamRecorder(limit=10)
        r.observe(SSEEvent(None, "x" * 100))
        self.assertFalse(r.recording)
        r.observe(SSEEvent(None, "[DONE]"))
        self.assertIsNone(r.finish(0.0, "req", 0))


class ChunkLogRecorderTest(unittest.TestCase):
    def test_response_collects_text_and_raw(self):
        r = _sansio.ChunkLogRecorder(limit=1000)
        r.observe(ChatChunk("a", {"n": 1}))
        r.observe(ChatChunk("b", {"n": 2}))
        self.assertEqual(r.response(), {"text": "ab", "chunks": [{"n": 1}, {"n": 2}]})

    def test_overflow_reports_truncated(self):
        r = _sansio.ChunkLogRecorder(limit=1)
        r.observe(ChatChunk("abc", {}))
        self.assertEqual(
            r.response(), {"text": None, "chunks": None, "truncated": True}
        )


if __name__ == "__main__":
    unittest.main()
