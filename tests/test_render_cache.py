from concurrent.futures import ThreadPoolExecutor
import unittest

from PIL import Image

from src.card_render import _RenderCache


class RenderCacheTests(unittest.TestCase):
    def test_recency_and_byte_budget(self):
        cache = _RenderCache(2, 1)
        mask = Image.new("L", (512, 512))
        cache[1] = cache[2] = mask
        self.assertIs(cache.get(1), mask)
        cache[3] = mask
        self.assertIsNone(cache.get(2))
        cache[4] = Image.new("RGBA", (512, 512))
        self.assertEqual((len(cache), cache.bytes), (1, 1024**2))
        cache[5] = Image.new("RGBA", (513, 512))
        self.assertIsNone(cache.get(5))
        self.assertEqual((cache.hits, cache.misses, cache.evictions), (1, 2, 3))

    def test_file_generations_replace_only_matching_sizes(self):
        cache = _RenderCache(8, versioned=True)
        for i in range(1000):
            cache["avatar", i, 100, 64] = i
        cache["avatar", 999, 100, 128] = 7
        self.assertEqual(len(cache), 2)
        self.assertIsNone(cache.get(("avatar", 0, 100, 64)))
        self.assertEqual(cache.get(("avatar", 999, 100, 64)), 999)
        cache.clear()
        self.assertEqual((len(cache), cache.hits, cache.misses), (0, 0, 0))

    def test_concurrent_updates(self):
        cache = _RenderCache(16, 1)
        image = Image.new("RGBA", (128, 128))

        def put(i):
            cache[i % 24] = image
            cache.get(i % 24)

        with ThreadPoolExecutor(4) as pool:
            list(pool.map(put, range(1000)))
        self.assertEqual(len(cache), 16)
        self.assertEqual(cache.bytes, 1024**2)
