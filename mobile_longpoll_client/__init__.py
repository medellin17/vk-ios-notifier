"""VK mobile-token LongPoll client (official-app token, no browser)."""

from .client import VkMobileApi, VKAuthError, VKError, build_poll_params
from .config import get_app_token

__all__ = ["VkMobileApi", "VKAuthError", "VKError", "build_poll_params", "get_app_token"]
