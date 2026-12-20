from flask import Blueprint, request, render_template, flash, redirect, url_for, g, session
from middleware.auth import login_required
from modules.utils import is_valid_password
from db.domain import account

bp = Blueprint('password', __name__, url_prefix='/password')


@bp.route('', methods=['GET'])
@login_required
def index():
    return render_template('manage/password/index.html')


@bp.route('', methods=['POST'])
@login_required
def update():
    new = request.form.get('new_password', '')
    validation = is_valid_password(new)
    if not validation.success:
        flash(validation.detail, 'error')
    elif new != request.form.get('confirm_password'):
        flash('비밀번호 확인이 일치하지 않습니다.', 'error')
    elif not account.change_password(g.session.data['account_id'], request.form.get('current_password', ''), new):
        flash('현재 비밀번호가 올바르지 않습니다.', 'error')
    else:
        session.clear()
        flash('변경한 비밀번호로 다시 로그인하세요.', 'success')
        return redirect(url_for('router.client.login'))
    return render_template('manage/password/index.html')
