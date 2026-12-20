import os
import re

from flask import Blueprint, request
from middleware.auth import terminal_auth_token_required
from modules.providers import fetch, ProviderError
from modules.utils import ResultDTO

bp = Blueprint('everline', __name__, url_prefix='/everline')


def relay(resource, **params):
    base = os.getenv('EVERLINE_API_SERVER', '').strip().rstrip('/')
    if not base:
        raise ProviderError("에버라인 서버 주소가 설정되지 않았습니다.", 503)
    payload = fetch(f"{base}/api/{resource}", params)
    data = payload.get("data")
    if payload.get("code") != 200 or not isinstance(data, dict):
        raise ProviderError("에버라인 응답을 확인하세요.")
    if resource == "train" and not isinstance(data.get("train_list"), list):
        raise ProviderError("열차 목록을 확인하세요.")
    return ResultDTO(200, 'OK', data).to_response()


@bp.get('/train')
@terminal_auth_token_required
def train():
    return relay('train')


@bp.get('/station')
@terminal_auth_token_required
def station():
    code = request.args.get('code', '').strip().upper()
    if not re.fullmatch(r'Y1(?:1[0-9]|2[0-4])', code):
        return ResultDTO(400, '역 코드(Y110~Y124)를 확인하세요.').to_response()
    return relay('station', code=code)
