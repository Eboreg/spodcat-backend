from __future__ import annotations

from typing import TYPE_CHECKING

from django.apps import apps


if TYPE_CHECKING:
    from rest_framework.request import Request


class LogRequestMixin:
    def log_request(self, request: Request, log_model_name: str, **kwargs):
        if apps.is_installed("spodcat.logs"):
            from spodcat.logs.tasks import log_request

            log_request.enqueue(
                log_model_name,
                user_agent=request.headers.get("User-Agent", ""),
                remote_addr=request.META.get("REMOTE_ADDR", None),
                referrer=request.headers.get("Referer", ""),
                path_info=request.path_info,
                **kwargs,
            )
