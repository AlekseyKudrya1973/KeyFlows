"""По запросу читаем только адрес последнего стабильного выпуска KeyFlows."""
from __future__ import annotations

import re
from urllib.request import Request, urlopen

RELEASES = "https://github.com/AlekseyKudrya1973/KeyFlows/releases"


def version(value: str) -> tuple[int, ...]:
    if not re.fullmatch(r"[0-9]{1,6}\.[0-9]{1,6}\.[0-9]{1,6}", value):
        raise ValueError("Invalid release number")
    return tuple(map(int, value.split(".")))


def latest() -> str:
    request = Request(RELEASES + "/latest", method="HEAD",
                      headers={"User-Agent": "KeyFlows-update-check"})
    with urlopen(request, timeout=10) as response:
        url = response.geturl()
    prefix = RELEASES + "/tag/v"
    if not url.startswith(prefix):
        raise ValueError("Unexpected release URL")
    tag = url[len(prefix):]
    version(tag)
    return tag


def release_url(tag: str) -> str:
    version(tag)
    return RELEASES + "/tag/v" + tag
