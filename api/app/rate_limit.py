"""Kuota lintas proses. Satu jendela dimulai saat permintaan pertama."""
from hashlib import sha256

from redis import Redis
from redis.backoff import NoBackoff
from redis.retry import Retry


# Hitung dan pasang TTL dalam satu operasi. Penolakan tidak memperpanjang jendela.
_CONSUME = """
local count = redis.call('INCR', KEYS[1])
local ttl = redis.call('PTTL', KEYS[1])
if count == 1 or ttl < 0 then
    redis.call('PEXPIRE', KEYS[1], ARGV[2])
    ttl = tonumber(ARGV[2])
end
if count > tonumber(ARGV[1]) then
    return math.max(1, math.ceil(ttl / 1000))
end
return 0
"""


class RateLimiter:
    def __init__(self, url: str):
        try:
            self._redis = Redis.from_url(
                url, socket_connect_timeout=1, socket_timeout=1, max_connections=40,
                retry=Retry(NoBackoff(), 0),
            )
        except (ValueError, TypeError):
            raise ValueError("Konfigurasi REDIS_URL tidak valid") from None

    def consume(self, scope: str, identity: str, limit: int) -> int:
        """Kembalikan detik tunggu, atau nol jika diizinkan."""
        digest = sha256(identity.encode()).hexdigest()
        return int(self._redis.eval(_CONSUME, 1, f"mp:rate:v1:{scope}:{digest}", limit, 60000))

    def close(self) -> None:
        self._redis.close()
