from feedgen.ext.podcast import PodcastExtension as BasePodcastExtension
from feedgen.ext.podcast_entry import PodcastEntryExtension  # noqa: F401
from feedgen.util import xml_elem


class PodcastExtension(BasePodcastExtension):
    def __init__(self):
        super().__init__()
        self.__itunes_applepodcastsverify = None

    def extend_rss(self, rss_feed):
        super().extend_rss(rss_feed)
        ITUNES_NS = "http://www.itunes.com/dtds/podcast-1.0.dtd"
        channel = rss_feed[0]

        if self.__itunes_applepodcastsverify:
            token = xml_elem("{%s}applepodcastsverify" % ITUNES_NS, channel)
            token.text = self.__itunes_applepodcastsverify

        return rss_feed

    def itunes_applepodcastsverify(self, token: str | None = None) -> str | None:
        if token is not None:
            self.__itunes_applepodcastsverify = token
        return self.__itunes_applepodcastsverify
