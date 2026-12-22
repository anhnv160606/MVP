import threading
from collections.abc import Callable
from typing import Any, cast

from config.settings import Settings
from supabase import Client, create_client


class ThreadLocalClient:
    """Client supabase riêng cho từng thread, dùng như một ``Client``.

    Client supabase gửi qua httpx HTTP/2; nhiều thread (threadpool của FastAPI, thread đọc
    playbook song song) dùng chung một kết nối làm hỏng trạng thái nén header
    (``RuntimeError: deque mutated during iteration`` trong hpack, ``LocalProtocolError``).
    Mỗi thread tạo client của mình ở lần dùng đầu và giữ lại cho các lần sau.
    """

    thread_safe = True

    def __init__(self, factory: Callable[[], Any]):
        self._factory = factory
        self._local = threading.local()

    def _client(self) -> Any:
        client = getattr(self._local, "client", None)
        if client is None:
            client = self._local.client = self._factory()
        return client

    def __getattr__(self, name: str) -> Any:
        return getattr(self._client(), name)


def get_supabase_client(settings: Settings) -> Client:
    if not settings.supabase_configured:
        raise ValueError("Supabase chưa được cấu hình. Vui lòng kiểm tra biến môi trường.")
    url, key = str(settings.supabase_url), settings.supabase_key.get_secret_value()
    return cast(Client, ThreadLocalClient(lambda: create_client(url, key)))
