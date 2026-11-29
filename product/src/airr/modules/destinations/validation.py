"""Strict HTTPS/TLS destination policy and DNS-to-connect IP guard."""

import ipaddress
import queue
import re
import socket
import threading
from urllib.parse import urlsplit

_HOST = re.compile(
    r"(?=.{1,253}\Z)[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)+\Z"
)
DNS_TIMEOUT_SECONDS = 3.0
_resolver_slots = threading.BoundedSemaphore(2)


def _resolve_bounded(hostname: str, port: int = 443):
    # OS DNS calls may outlive a timeout. Bound outstanding daemon calls as well as wait time.
    if not _resolver_slots.acquire(blocking=False):
        raise ValueError("Destination resolver is unavailable")
    result = queue.Queue(maxsize=1)

    def resolve():
        try:
            result.put((socket.getaddrinfo(hostname, port, type=socket.SOCK_STREAM), None))
        except Exception as error:
            result.put((None, error))
        finally:
            _resolver_slots.release()

    threading.Thread(target=resolve, daemon=True).start()
    try:
        addresses, error = result.get(timeout=DNS_TIMEOUT_SECONDS)
    except queue.Empty:
        raise ValueError("Destination DNS deadline exceeded") from None
    if error is not None:
        raise ValueError("Destination DNS cannot be resolved safely") from None
    return addresses


def validate_public_hostname(raw_host: str) -> str:
    hostname = (raw_host or "").strip().lower()
    if (
        not hostname
        or any(ord(char) < 33 for char in hostname)
        or hostname.endswith((".local", ".internal", ".localhost", ".test", ".invalid"))
    ):
        raise ValueError("Host must be a public DNS hostname")
    try:
        ipaddress.ip_address(hostname)
    except ValueError:
        pass
    else:
        raise ValueError("IP-literal destinations are forbidden")
    if not _HOST.fullmatch(hostname) or hostname.startswith("xn--"):
        raise ValueError("Invalid public DNS hostname")
    return hostname


def validate_destination_url(url: str, *, allow_query: bool = False) -> str:
    if not isinstance(url, str) or not 12 <= len(url) <= 2048:
        raise ValueError("Invalid destination URL")
    try:
        value = urlsplit(url)
        hostname = (value.hostname or "").lower()
        port = value.port
    except ValueError:
        raise ValueError("Invalid destination URL") from None
    if (
        value.scheme != "https"
        or not hostname
        or value.username is not None
        or value.password is not None
        or value.fragment
        or (value.query and not allow_query)
        or port not in (None, 443)
        or "\\" in url
        or any(ord(char) < 33 for char in url)
    ):
        raise ValueError("Destination must be a public HTTPS endpoint")
    validate_public_hostname(hostname)
    return url


def resolve_public_host_ip(hostname: str, port: int = 443) -> tuple[str, str]:
    clean_host = validate_public_hostname(hostname)
    try:
        addresses = _resolve_bounded(clean_host, port)
    except (OSError, ValueError) as error:
        raise ValueError("Destination DNS cannot be resolved safely") from error
    unique = set()
    for address in addresses:
        ip = ipaddress.ip_address(address[4][0])
        if not ip.is_global:
            raise ValueError("Destination DNS returned a non-public IP")
        unique.add(str(ip))
    if not unique:
        raise ValueError("Destination has no public addresses")
    return clean_host, sorted(unique)[0]


def resolved_public_ips(url: str, *, allow_query: bool = False) -> tuple[str, str]:
    value = urlsplit(validate_destination_url(url, allow_query=allow_query))
    return resolve_public_host_ip(value.hostname or "", 443)
