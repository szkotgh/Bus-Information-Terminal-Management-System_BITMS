from importlib.resources import files

from flask import Blueprint, redirect, render_template, url_for

from middleware.auth import login_required
from router.api.openapi import DOCUMENT

bp = Blueprint('swagger', __name__, static_folder=str(files('flask_swagger_ui') / 'dist'),
               static_url_path='/swagger/assets')


@bp.before_request
@login_required
def require_session():
    """Protect the documentation, its schema and all locally served assets."""


@bp.get('/swagger')
def index():
    return render_template('manage/api/swagger.html', title='BITMS API 문서')


@bp.get('/swagger/openapi.json')
def spec():
    return DOCUMENT


@bp.get('/weather')
def weather():
    return redirect(url_for('.index', _anchor='/날씨와 대기질'))


@bp.get('/everline')
def everline():
    return redirect(url_for('.index', _anchor='/에버라인'))
