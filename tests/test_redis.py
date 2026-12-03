from unittest.mock import patch, MagicMock
import redis
from django.conf import settings
from django.test import SimpleTestCase


class RedisConfigAndClientTests(SimpleTestCase):
    def test_redis_broker_and_backend_settings_exist(self):
        """Celery broker and result backend should point to Redis URLs."""
        self.assertTrue(
            settings.CELERY_BROKER_URL.startswith(("redis://", "rediss://"))
        )
        self.assertTrue(
            settings.CELERY_RESULT_BACKEND.startswith(("redis://", "rediss://"))
        )

    @patch("redis.Redis")
    def test_redis_ping_set_get_and_delete(self, mock_redis_cls):
        mock_client = MagicMock()
        mock_client.ping.return_value = True
        mock_client.get.return_value = b"cached_value"
        mock_client.delete.return_value = 1
        mock_redis_cls.return_value = mock_client

        r = redis.Redis(host=settings.REDIS_HOST, port=int(settings.REDIS_PORT))
        self.assertTrue(r.ping())

        r.set("echome:test", "cached_value")
        self.assertEqual(r.get("echome:test"), b"cached_value")
        self.assertEqual(r.delete("echome:test"), 1)

    @patch("redis.Redis")
    def test_redis_setex_with_ttl(self, mock_redis_cls):
        mock_client = MagicMock()
        mock_client.setex.return_value = True
        mock_redis_cls.return_value = mock_client

        r = redis.Redis(host=settings.REDIS_HOST, port=int(settings.REDIS_PORT))
        self.assertTrue(r.setex("echome:temp", 60, "temp_val"))
        mock_client.setex.assert_called_once_with("echome:temp", 60, "temp_val")

    @patch("redis.Redis")
    def test_redis_connection_error_is_raised(self, mock_redis_cls):
        mock_client = MagicMock()
        mock_client.ping.side_effect = redis.ConnectionError("Redis offline")
        mock_redis_cls.return_value = mock_client

        r = redis.Redis(host="127.0.0.1", port=6379)
        with self.assertRaises(redis.ConnectionError):
            r.ping()