from __future__ import annotations

from typing import TYPE_CHECKING

from django.apps import apps
from django.tasks import task


if TYPE_CHECKING:
    from spodcat.logs.models import RequestLog


@task
def log_request(log_model_name: str, **kwargs):
    log_class: type[RequestLog] = apps.get_model("spodcat_logs", log_model_name)
    log_class.create(**kwargs)
