import os
from dataclasses import dataclass

from service import BusinessError


@dataclass(frozen=True)
class SwapConfig:
    site_id: str | None
    peer_id: str | None
    peer_url: str | None

    @property
    def enabled(self):
        return self.peer_id is not None and self.peer_url is not None


def load_config(env=None):
    env = os.environ if env is None else env
    site_id = env.get('CLASSROOM_SITE') or None
    peer_id = env.get('CLASSROOM_PEER_SITE') or None
    peer_url = env.get('CLASSROOM_PEER_URL') or None
    if peer_id is not None and peer_url is None:
        raise BusinessError(503, 'peer_not_configured',
                            'CLASSROOM_PEER_URL is required when CLASSROOM_PEER_SITE is set')
    if peer_id is not None and site_id is not None and peer_id == site_id:
        raise BusinessError(503, 'peer_not_configured', 'A site cannot be its own peer')
    return SwapConfig(site_id, peer_id, peer_url)


def require_config(config):
    if config is None or not config.enabled:
        raise BusinessError(503, 'peer_not_configured', 'Cross-site swapping is not configured for this site')
    return config
