import os

os.environ.setdefault("DEBUG", "true")

from config.settings import *  # noqa: E402,F403

# Fast hashing in tests only.
PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
REST_FRAMEWORK = {**REST_FRAMEWORK, "DEFAULT_THROTTLE_RATES": {"auth": "1000/min"}}  # noqa: F405

# Tests never depend on the developer's environment.
EXTRACTOR = "rules"
REDIS_URL = ""
CELERY_TASK_ALWAYS_EAGER = True
STT_MODEL = ""
PAYMENT_PROVIDER = "fake"
PAYMENT_WEBHOOK_SECRET = "whsec_test"
CHANNEL_LAYERS = {"default": {"BACKEND": "channels.layers.InMemoryChannelLayer"}}
