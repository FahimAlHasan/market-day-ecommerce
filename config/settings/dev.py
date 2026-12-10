import os

from .base import *  # noqa: F403

SECRET_KEY = os.environ.get(
    "DJANGO_SECRET_KEY",
    "insecure-local-development-key-only",
)
DEBUG = True
ALLOWED_HOSTS = ["localhost", "127.0.0.1"]
