"""HTTP adapters used only by BITMS. Never propagate URLs containing service keys."""
from functools import lru_cache
import os
from time import monotonic
from urllib.parse import unquote

import requests


class ProviderError(Exception):
    def __init__(self, message, status=502):
        self.status = status
        super().__init__(message)


def fetch(url, params):
    try:
        response = requests.get(url, params=params, timeout=(3, 7), allow_redirects=False)
        if response.status_code != 200:
            raise ProviderError(f"정보 제공 서버가 HTTP {response.status_code}을 반환했습니다.")
        body = response.json()
    except requests.Timeout:
        raise ProviderError("정보 제공 서버 응답 시간이 초과되었습니다.", 504) from None
    except (requests.RequestException, ValueError):
        raise ProviderError("정보 제공 서버의 응답을 읽지 못했습니다.") from None
    if not isinstance(body, dict):
        raise ProviderError("정보 제공 서버의 응답 형식이 올바르지 않습니다.")
    return body


def public_data(path, ttl, **params):
    return _load(path, tuple(sorted(params.items())), int(monotonic() // ttl))


@lru_cache(maxsize=512)
def _load(path, params, bucket):
    key = os.getenv("DATA_GO_KR_SERVICEKEY", "").strip()
    if not key:
        raise ProviderError("BITMS 공공데이터 인증키가 설정되지 않았습니다.", 503)
    payload = fetch("https://apis.data.go.kr/" + path, dict(params, serviceKey=unquote(key)))
    data = payload.get("response")
    if not isinstance(data, dict):
        raise ProviderError("공공데이터 응답을 확인하세요.")
    bus = path.startswith("6410000/")
    header = data.get("msgHeader" if bus else "header")
    if not isinstance(header, dict):
        raise ProviderError("공공데이터 응답 헤더가 없습니다.")
    code = str(header.get("resultCode"))
    if bus and code in ("4", "04"):
        return {}
    if code not in ("0", "00"):
        raise ProviderError(f"공공데이터 조회 실패 (코드 {code if code.isdecimal() else '-'})")
    body = data.get("msgBody" if bus else "body")
    if bus and body in ("", None):
        return {}
    if not isinstance(body, dict):
        raise ProviderError("공공데이터 응답 본문이 없습니다.")
    return body


def rows(value):
    if not value:
        return []
    items = [value] if isinstance(value, dict) else value
    if not isinstance(items, list) or not all(isinstance(row, dict) for row in items):
        raise ProviderError("공공데이터 목록 형식이 올바르지 않습니다.")
    return items
