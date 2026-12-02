import unittest

from floodlens.ratelimit import RateLimiter


class RateLimiterTests(unittest.TestCase):
    def test_window_slides_and_keys_are_separate(self):
        now = [1000.0]
        limiter = RateLimiter(2, 60, clock=lambda: now[0])
        self.assertEqual(limiter.allow('a'), (True, 0))
        now[0] += 10
        self.assertEqual(limiter.allow('a'), (True, 0))
        self.assertEqual(limiter.allow('a'), (False, 50))
        self.assertEqual(limiter.allow('b'), (True, 0))
        now[0] += 50
        self.assertEqual(limiter.allow('a'), (True, 0))
        self.assertFalse(limiter.allow('a')[0])

    def test_rejects_nonsense_settings(self):
        for limit, window in ((0, 60), (1, 0)):
            with self.assertRaises(ValueError):
                RateLimiter(limit, window)


if __name__ == '__main__':
    unittest.main()
