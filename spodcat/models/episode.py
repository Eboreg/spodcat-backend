from __future__ import annotations

import datetime
import locale
import logging
import mimetypes
import os
import tempfile
from io import BytesIO
from time import struct_time
from typing import TYPE_CHECKING

import requests
from django.core.exceptions import ValidationError
from django.core.files import File
from django.core.files.images import ImageFile
from django.db import models
from django.utils.translation import gettext_lazy as _
from klaatu_python.utils import getitem0_nullable
from markdownify import markdownify
from slugify import slugify

from spodcat.dbfs import get_audio_file_dbfs_array
from spodcat.images import ImageData, generate_thumbnail
from spodcat.mediainfo import mediainfo
from spodcat.model_fields import MultipleChoiceField
from spodcat.settings import spodcat_settings
from spodcat.utils import delete_storage_file

from .functions import (
    episode_audio_file_storage,
    episode_audio_file_upload_to,
    episode_image_storage,
    episode_image_thumbnail_storage,
    episode_image_thumbnail_upload_to,
    episode_image_upload_to,
)
from .podcast_content import PodcastContent


if TYPE_CHECKING:
    from django.db.models.fields.related_descriptors import RelatedManager

    from spodcat.types import RssEntry

    from .episode_chapter import EpisodeChapter
    from .episode_song import EpisodeSong
    from .season import Season  # noqa: F401


logger = logging.getLogger(__name__)


def default_image_usage():
    return [
        Episode.ImageUsage.RSS,
        Episode.ImageUsage.FRONTEND,
        Episode.ImageUsage.SOCIAL_MEDIA,
        Episode.ImageUsage.MEDIA_SESSION,
    ]


class Episode(PodcastContent):
    class ImageUsage(models.TextChoices):
        RSS = "RSS", _("RSS feed")
        FRONTEND = "FRONTEND", _("Frontend thumbnails")
        SOCIAL_MEDIA = "SOCIAL_MEDIA", _("Social media sharing")
        MEDIA_SESSION = "MEDIA_SESSION", _("MediaSession metadata")

    audio_content_type = models.CharField(max_length=100, blank=True, verbose_name=_("audio content type"))
    audio_file = models.FileField(
        upload_to=episode_audio_file_upload_to,
        storage=episode_audio_file_storage,
        null=True,
        default=None,
        blank=True,
        verbose_name=_("audio file"),
        max_length=300,
    )
    audio_file_length = models.PositiveIntegerField(
        blank=True,
        default=0,
        db_index=True,
        verbose_name=_("audio file length"),
    )
    dbfs_array = models.JSONField(blank=True, default=list, verbose_name=_("dBFS array"))
    duration_seconds = models.FloatField(blank=True, verbose_name=_("duration"), default=0.0, db_index=True)
    image = models.ImageField(
        null=True,
        default=None,
        blank=True,
        upload_to=episode_image_upload_to,
        storage=episode_image_storage,
        verbose_name=_("image"),
        max_length=300,
    )
    image_height = models.PositiveIntegerField(null=True, default=None)
    image_mimetype = models.CharField(max_length=50, null=True, default=None)
    image_thumbnail = models.ImageField(
        null=True,
        default=None,
        blank=True,
        upload_to=episode_image_thumbnail_upload_to,
        storage=episode_image_thumbnail_storage,
        max_length=300,
    )
    image_thumbnail_height = models.PositiveIntegerField(null=True, default=None)
    image_thumbnail_mimetype = models.CharField(max_length=50, null=True, default=None)
    image_thumbnail_width = models.PositiveIntegerField(null=True, default=None)
    image_usage = MultipleChoiceField(
        choices=ImageUsage,
        default=default_image_usage,
        blank=True,
        verbose_name=_("use image for"),
    )
    image_width = models.PositiveIntegerField(null=True, default=None)
    number = models.FloatField(null=True, default=None, blank=True, verbose_name=_("number"))
    season = models.ForeignKey["Season"](
        "spodcat.Season",
        on_delete=models.RESTRICT,
        related_name="episodes",
        verbose_name=_("season"),
        null=True,
        blank=True,
        default=None,
    )

    songs: RelatedManager[EpisodeSong]
    chapters: RelatedManager[EpisodeChapter]

    class Meta:
        verbose_name = _("episode")
        verbose_name_plural = _("episodes")

    @property
    def chapters_url(self) -> str:
        return spodcat_settings.get_absolute_backend_url("spodcat:episode-chapters", args=(self.id,))

    @property
    def image_data(self) -> ImageData | None:
        if self.image:
            return ImageData(
                href=self.image.url,
                width=self.image_width,
                height=self.image_height,
                type=self.image_mimetype,
            )
        return None

    @property
    def image_thumbnail_data(self) -> ImageData | None:
        if self.image_thumbnail:
            return ImageData(
                href=self.image_thumbnail.url,
                width=self.image_thumbnail_width,
                height=self.image_thumbnail_height,
                type=self.image_thumbnail_mimetype,
            )
        return None

    @property
    def number_string(self) -> str | None:
        if self.number is not None:
            try:
                locale.setlocale(locale.LC_NUMERIC, ("sv_SE", "UTF-8"))
            except Exception as e:
                logger.error("Could not set locale", exc_info=e)
            return f"{self.number:n}"
        return None

    @property
    def whole_number(self) -> int | None:
        """Only returns episode number if it's not fractional."""
        if self.number is not None and self.number % 1 == 0:
            return int(self.number)
        return None

    def __str__(self):
        number_string = self.number_string
        if number_string is not None:
            return f"{number_string}. {self.name}"
        return self.name

    def _get_base_slug(self) -> str:
        base_slug = slugify(self.name)
        if self.number is not None:
            number = int(self.number) if self.number % 1 == 0 else self.number
            base_slug = f"{number}-" + base_slug
        return base_slug

    def clean(self):
        if not self.audio_file and not self.is_draft:
            raise ValidationError(
                {"audio_file": _("A non-draft episode must have an audio file. Upload a file or mark this as draft.")}
            )

    def generate_audio_filename(self) -> tuple[str, str]:
        suffix = mimetypes.guess_extension(self.audio_content_type)
        if not suffix:
            if self.audio_content_type:
                suffix = "." + self.audio_content_type.split("/")[-1]
            else:
                suffix = ""
        assert suffix is not None
        return self.generate_filename_stem(), suffix

    def generate_filename_stem(self) -> str:
        numbers = []
        name = ""

        if self.season:
            numbers.append(f"S{self.season.number:02d}")
        if self.number is not None:
            numbers.append(f"E{self.number:02d}")
        if numbers:
            name += "".join(numbers) + "-"
        name += slugify(self.name, max_length=50)

        return name

    def get_audio_file_url(self) -> str | None:
        if spodcat_settings.USE_INTERNAL_AUDIO_PROXY or spodcat_settings.USE_INTERNAL_AUDIO_REDIRECT:
            return spodcat_settings.get_absolute_backend_url("spodcat:episode-audio", kwargs={"pk": self.pk})
        if self.audio_file:
            return self.audio_file.url
        return None

    def get_dbfs_and_duration(self, filename: str | None = None, delete_file: bool = False):
        if filename is None:
            assert self.audio_file.name
            _, extension = os.path.splitext(os.path.basename(self.audio_file.name))
            with tempfile.NamedTemporaryFile(suffix=extension, delete=False) as temp_file:
                temp_file.write(self.audio_file.read())
            delete_file = True
            filename = temp_file.name

        info = mediainfo(filename)
        duration_seconds = float(info["duration"])

        if duration_seconds != self.duration_seconds:
            self.duration_seconds = duration_seconds
            self.save(update_fields=["duration_seconds"])

        self.dbfs_array = get_audio_file_dbfs_array(
            filename,
            duration_seconds=duration_seconds,
            sample_rate=int(info["sample_rate"]),
        )
        self.save(update_fields=["dbfs_array"])

        if delete_file:
            os.unlink(filename)

    def handle_uploaded_image(self, save: bool = False):
        delete_storage_file(self.image_thumbnail)
        if self.image:
            mimetype = generate_thumbnail(self.image, self.image_thumbnail, 150, save)
            self.image_mimetype = mimetype
            self.image_thumbnail_mimetype = mimetype
            self.image_height = self.image.height
            self.image_width = self.image.width
            self.image_thumbnail_height = self.image_thumbnail.height
            self.image_thumbnail_width = self.image_thumbnail.width
        else:
            self.image_mimetype = None
            self.image_thumbnail_mimetype = None
            self.image_height = None
            self.image_width = None
            self.image_thumbnail_height = None
            self.image_thumbnail_width = None
        if save:
            self.save()

    def update_from_feed(self, entry: RssEntry):
        from .season import Season

        try:
            self.number = int(entry["itunes_episode"]) if "itunes_episode" in entry else None
        except Exception:
            pass

        try:
            season_number = int(entry["itunes_season"]) if "itunes_season" in entry else None
            if season_number is not None:
                self.season = Season.objects.get_or_create(number=season_number, podcast=self.podcast)[0]
        except Exception:
            pass

        self.name = markdownify(entry["title"])

        if "description" in entry:
            self.description = markdownify(entry["description"])

        if "published_parsed" in entry and isinstance(entry["published_parsed"], struct_time):
            self.published = datetime.datetime(
                year=entry["published_parsed"].tm_year,
                month=entry["published_parsed"].tm_mon,
                day=entry["published_parsed"].tm_mday,
                hour=entry["published_parsed"].tm_hour,
                minute=entry["published_parsed"].tm_min,
                second=entry["published_parsed"].tm_sec,
                tzinfo=datetime.timezone.utc,
            )

        if "itunes_duration" in entry and entry["itunes_duration"]:
            if isinstance(entry["itunes_duration"], str) and ":" in entry["itunes_duration"]:
                parts = entry["itunes_duration"].split(":")
                duration_seconds = float(parts[-1])
                if len(parts) > 1:
                    duration_seconds += float(parts[-2]) * 60
                if len(parts) > 2:
                    duration_seconds += float(parts[-3]) * 60 * 60
                self.duration_seconds = duration_seconds
            else:
                try:
                    self.duration_seconds = float(entry["itunes_duration"])
                except ValueError:
                    pass

        if "image" in entry and "href" in entry["image"] and entry["image"]["href"]:
            logger.info("Importing episode image: %s", entry["image"]["href"])
            response = requests.get(entry["image"]["href"], timeout=10)
            if response.ok:
                suffix = ""
                content_type = response.headers.get("Content-Type", "")
                if content_type:
                    suffix = mimetypes.guess_extension(content_type) or ("." + content_type.split("/")[-1])
                delete_storage_file(self.image)
                self.image.save(
                    name=f"{self.generate_filename_stem()}{suffix}",
                    content=ImageFile(file=BytesIO(response.content)),
                    save=False,
                )
                self.handle_uploaded_image()

        if "links" in entry:
            link = getitem0_nullable(entry["links"], lambda link: link.get("rel", "") == "enclosure")
            if link and "href" in link:
                logger.info("Fetching audio file: %s", link["href"])
                response = requests.get(link["href"], timeout=60)

                if response.ok:
                    delete_storage_file(self.audio_file)
                    self.audio_content_type = response.headers.get("Content-Type", "")
                    prefix, suffix = self.generate_audio_filename()
                    filename = f"{prefix}{suffix}"

                    with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as temp_file:
                        logger.info("Saving audio file: %s", filename)
                        temp_file.write(response.content)
                        self.audio_file.save(name=filename, content=File(file=temp_file), save=False)

                    info = mediainfo(temp_file.name)
                    self.duration_seconds = float(info["duration"])
                    self.audio_file_length = len(response.content)
                    logger.info("Updating dBFS array for audio file")
                    self.dbfs_array = get_audio_file_dbfs_array(
                        temp_file.name,
                        duration_seconds=self.duration_seconds,
                        sample_rate=info["sample_rate"],
                    )
                    os.unlink(temp_file.name)

        self.save()
