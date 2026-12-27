import time

import pytest
from diskcache import Cache

from robotoff.utils import cache as cache_module
from robotoff.utils.cache import cache_http_request, disk_cache


class FakeRequest:
    def __init__(self, content):
        self.content = content


class CallbackFunctions:
    get_bytes_called = False
    get_none_called = False
    get_bytes_with_expire_called = False

    # Test caching of a function that returns bytes
    @classmethod
    def get_bytes(cls):
        cls.get_bytes_called = True
        return FakeRequest(b"test bytes")

    # Test caching of a function that returns None
    @classmethod
    def get_none(cls):
        cls.get_none_called = True
        return None

    # Test caching with a custom cache expiration time
    @classmethod
    def get_bytes_with_expire(cls):
        cls.get_bytes_with_expire_called = True
        return FakeRequest(b"test bytes with expire")


@pytest.fixture
def clear_disk_cache():
    disk_cache.evict("unit_test")
    yield
    disk_cache.evict("unit_test")


def test_cache_http_request(clear_disk_cache):
    cached_bytes = cache_http_request(
        "test_key", cache=disk_cache, func=CallbackFunctions.get_bytes, tag="unit_test"
    )
    assert cached_bytes == b"test bytes"
    assert CallbackFunctions.get_bytes_called is True
    CallbackFunctions.get_bytes_called = False

    cache_http_request(
        key="test_key",
        cache=disk_cache,
        func=CallbackFunctions.get_bytes,
        tag="unit_test",
    )
    assert CallbackFunctions.get_bytes_called is False
    del disk_cache["test_key"]

    cached_none = cache_http_request(
        key="test_key_none",
        cache=disk_cache,
        func=CallbackFunctions.get_none,
        tag="unit_test",
    )
    assert cached_none is None

    cached_bytes_with_expire = cache_http_request(
        key="test_key_with_expire",
        cache=disk_cache,
        func=CallbackFunctions.get_bytes_with_expire,
        cache_expire=0.1,
        tag="unit_test",
    )
    assert cached_bytes_with_expire == b"test bytes with expire"
    assert CallbackFunctions.get_bytes_with_expire_called is True
    CallbackFunctions.get_bytes_with_expire_called = False

    # Wait for the cache to expire
    time.sleep(0.1)

    cached_bytes_with_expire = cache_http_request(
        key="test_key_with_expire",
        cache=disk_cache,
        func=CallbackFunctions.get_bytes_with_expire,
    )
    assert cached_bytes_with_expire == b"test bytes with expire"
    # Check that the function was called again
    assert CallbackFunctions.get_bytes_with_expire_called is True
    del disk_cache["test_key_with_expire"]


def test_cache_http_request_uses_provided_cache(tmp_path, monkeypatch):
    custom_cache = Cache(tmp_path / "custom")
    global_cache = Cache(tmp_path / "global")
    monkeypatch.setattr(cache_module, "disk_cache", global_cache)
    calls = 0

    def fetch():
        nonlocal calls
        calls += 1
        return FakeRequest(b"custom bytes")

    try:
        key = "test_custom_cache_key"
        assert (
            cache_http_request(key, cache=custom_cache, func=fetch) == b"custom bytes"
        )
        assert (
            cache_http_request(key, cache=custom_cache, func=fetch) == b"custom bytes"
        )
        assert calls == 1
        assert custom_cache.get(key) == b"custom bytes"
        assert global_cache.get(key) is None
    finally:
        custom_cache.close()
        global_cache.close()
