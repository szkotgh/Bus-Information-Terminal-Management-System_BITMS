from flask import Blueprint, g, make_response, request
from middleware.auth import terminal_auth_token_required
import modules.utils as utils
from modules.extensions import csrf
import db.domain.screen_show as db_screen_show

bp = Blueprint('terminal', __name__, url_prefix='/terminal')
csrf.exempt(bp)

@bp.route('', methods=['GET'])
@terminal_auth_token_required
def index():
    return utils.ResultDTO(200, g.terminal.message, data=dict(g.terminal.data)).to_response()

@bp.route('/screen_preset', methods=['GET'])
@terminal_auth_token_required
def get_screen_preset():
    tid = g.terminal.data['id']
    mode = request.args.get('mode')
    if mode in ('start', 'check'):
        active = db_screen_show.deployment(tid, start=mode == 'start')
    else:
        active = db_screen_show.active_screens(tid)
    response = make_response(utils.ResultDTO(200, "화면 목록을 조회했습니다.", data=active).to_response())
    response.headers['X-BITMS-Client-IP'] = utils.get_client_ip()
    response.headers['Cache-Control'] = 'no-store'
    return response
