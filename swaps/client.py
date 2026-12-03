import json
from http.client import HTTPConnection
from urllib.parse import urlsplit

from service import BusinessError


class PeerError(BusinessError):
    """A definite rejection received from the peer site."""

    def __init__(self, status, code, message, payload=None):
        super().__init__(status, code, message)
        self.payload = payload


class PeerUnavailable(Exception):
    """The peer site could not be reached or its reply was lost."""


class PeerClient:
    def __init__(self, base_url, timeout=4):
        parts = urlsplit(base_url)
        if parts.scheme != 'http' or not parts.hostname or parts.query or parts.fragment:
            raise BusinessError(503, 'peer_not_configured', 'Peer URL must be an absolute http base URL')
        self.host = parts.hostname
        self.port = parts.port or 80
        self.prefix = parts.path.rstrip('/')
        self.timeout = timeout

    def post(self, path, value):
        connection = HTTPConnection(self.host, self.port, timeout=self.timeout)
        try:
            connection.request('POST', self.prefix + path, json.dumps(value),
                               {'Content-Type': 'application/json'})
            response = connection.getresponse()
            payload = json.loads(response.read().decode('utf-8'))
        except (OSError, ValueError, json.JSONDecodeError) as error:
            raise PeerUnavailable(str(error)) from error
        finally:
            connection.close()
        if response.status != 200:
            code = payload.get('error', 'peer_rejected') if isinstance(payload, dict) else 'peer_rejected'
            message = payload.get('message', 'Peer rejected the swap') if isinstance(payload, dict) else str(payload)
            raise PeerError(response.status, code, message, payload)
        return payload
