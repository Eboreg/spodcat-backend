import logging
import os
import tempfile

from django.tasks import task

from spodcat.dbfs import get_audio_file_dbfs_array
from spodcat.mediainfo import mediainfo
from spodcat.models.episode import Episode


logger = logging.getLogger(__name__)


@task
def handle_episode_audio(episode_id: str):
    episode = Episode.objects.get(id=episode_id)
    assert episode.audio_file.name
    _, extension = os.path.splitext(os.path.basename(episode.audio_file.name))

    with tempfile.NamedTemporaryFile(suffix=extension) as temp_file:
        logger.info(
            "get_episode_dbfs_array: task started, episode_id=%s, temp_file=%s",
            episode_id,
            temp_file.name,
        )

        temp_file.write(episode.audio_file.read())
        temp_file.flush()

        info = mediainfo(temp_file.name)
        duration_seconds = float(info["duration"])

        if duration_seconds != episode.duration_seconds:
            episode.duration_seconds = duration_seconds
            episode.save(update_fields=["duration_seconds"])

        episode.dbfs_array = get_audio_file_dbfs_array(
            temp_file.name,
            duration_seconds=duration_seconds,
            sample_rate=int(info["sample_rate"]),
        )
        episode.save(update_fields=["dbfs_array"])
