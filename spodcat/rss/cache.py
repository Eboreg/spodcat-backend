from abc import ABC, abstractmethod
from io import StringIO

from django.core.cache import caches
from django.core.cache.backends.base import DEFAULT_TIMEOUT

from spodcat.models.functions import rss_xml_storage
from spodcat.settings import spodcat_settings


class AbstractPodcastRssCache(ABC):
    def __init__(self, podcast_slug: str):
        self.podcast_slug = podcast_slug

    @abstractmethod
    def fetch(self) -> str | bytes | None: ...

    @abstractmethod
    def save(self, rss: str | bytes): ...


class PodcastRssFileCache(AbstractPodcastRssCache):
    def __init__(self, podcast_slug: str):
        super().__init__(podcast_slug)
        self.storage = rss_xml_storage()
        self.path = f"rss/{self.podcast_slug}.rss.xml"

    def fetch(self) -> str | bytes | None:
        if self.storage.exists(self.path):
            with self.storage.open(self.path, "rt") as f:
                return f.read()

        return None

    def save(self, rss: str | bytes):
        rss = rss.decode() if isinstance(rss, bytes) else rss
        if self.storage.exists(self.path):
            self.storage.delete(self.path)
        rss_buffer = StringIO(rss)
        self.storage.save(self.path, rss_buffer)


class PodcastRssDjangoCache(AbstractPodcastRssCache):
    @property
    def cache_key(self) -> str:
        return spodcat_settings.RSS_CACHE.get("DJANGO_CACHE_KEY", "default")

    @property
    def timeout(self):
        if "DJANGO_CACHE_TIMEOUT" in spodcat_settings.RSS_CACHE:
            return spodcat_settings.RSS_CACHE.get("DJANGO_CACHE_TIMEOUT")
        return DEFAULT_TIMEOUT

    def fetch(self) -> str | bytes | None:
        cache = caches[self.cache_key]
        return cache.get("spodcat_rss", {}).get(self.podcast_slug)

    def save(self, rss: str | bytes):
        cache = caches[self.cache_key]
        rss_caches = cache.get("spodcat_rss", {})
        rss_caches[self.podcast_slug] = rss
        cache.set("spodcat_rss", rss_caches, timeout=self.timeout)
