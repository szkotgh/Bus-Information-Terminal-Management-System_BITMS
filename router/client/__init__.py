from flask import Blueprint, redirect, render_template, request, session, url_for, flash, g
from middleware.auth import not_login_required, login_required, check_login_session
from . import manage
from db.domain import session as db_session, account
import modules.utils as utils

bp = Blueprint('client', __name__, url_prefix='/client')
bp.register_blueprint(manage.bp)


@bp.route('')
@check_login_session
def index():
    if account.needs_setup():
        return redirect(url_for('.setup'))
    current = g.session.data if 'session' in g else None
    return render_template('index.html', is_login=bool(current), current=current)


def start_session(account_id):
    result = db_session.create_session(account_id, utils.get_client_ip(), utils.get_user_agent(),
                                       utils.create_session_checksum_from_request())
    if not result.success:
        flash("세션을 생성하지 못했습니다. 다시 로그인하세요.", "error")
        return redirect(url_for('.login'))
    session.clear()
    session['session_id'] = result.data
    return redirect(url_for('.index'))


@bp.route('/setup', methods=['GET', 'POST'])
def setup():
    if not account.needs_setup():
        return redirect(url_for('.login'))
    if request.method == 'POST':
        try:
            account_id = create_from_form(owner=True)
        except ValueError as error:
            return registration_error(error, owner=True)
        else:
            return start_session(account_id)
    return render_template('login.html', setup=True, legacy=account.legacy_password() is not None)


def registration_error(error, *, owner):
    password = request.form.get('password', '')
    validation = utils.is_valid_password(password)
    errors = {}
    if not validation.success:
        errors['password_error'] = validation.detail
    if request.form.get('confirm_password') != password:
        errors['confirm_error'] = '비밀번호가 일치하지 않습니다.'
    if not errors:
        flash(str(error), 'error')
    if owner:
        return render_template('login.html', setup=True, legacy=account.legacy_password() is not None, **errors)
    return render_template('manage/accounts.html', accounts=account.list_accounts(), **errors)


def create_from_form(*, owner):
    password = request.form.get('password', '')
    if request.form.get('confirm_password') != password:
        raise ValueError("비밀번호 확인이 일치하지 않습니다.")
    return account.create(request.form.get('username', '').strip(), password, owner=owner,
                          previous=request.form.get('previous_password', ''))


@bp.route('/manage/accounts', methods=['GET', 'POST'])
@login_required
def accounts():
    if request.method == 'POST':
        try:
            create_from_form(owner=False)
        except ValueError as error:
            return registration_error(error, owner=False)
        else:
            flash('관리자 계정을 발급했습니다.', 'success')
            return redirect(url_for('.accounts'))
    return render_template('manage/accounts.html', accounts=account.list_accounts())


@bp.route('/login', methods=['GET', 'POST'])
@not_login_required
def login():
    if account.needs_setup():
        return redirect(url_for('.setup'))
    if request.method == 'POST':
        account_id = account.authenticate(request.form.get('username', '').strip(),
                                          request.form.get('password', ''))
        if account_id is not None:
            return start_session(account_id)
        flash("아이디 또는 비밀번호를 확인하세요.", "error")
        return render_template('login.html'), 401
    return render_template('login.html')


@bp.route('/logout')
@login_required
def logout():
    db_session.deactivate_session_by_session_id(session.get('session_id'))
    session.clear()
    return redirect(url_for('router.client.index'))
