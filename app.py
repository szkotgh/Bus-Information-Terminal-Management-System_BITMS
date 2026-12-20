from flask import Flask, send_file
from dotenv import load_dotenv
import os
import secrets

load_dotenv()
import flask_wtf.csrf as wtf_csrf
from modules.extensions import socketio, csrf
import modules.utils as utils
from modules.providers import ProviderError
import router
import sockets  # noqa: F401

app = Flask(__name__)
csrf.init_app(app)

app.secret_key = os.getenv('SECRET_KEY') or secrets.token_hex(32)
app.config['SESSION_COOKIE_NAME'] = 'sid'
app.config['SESSION_COOKIE_PATH'] = '/'
app.config['SESSION_COOKIE_DOMAIN'] = None
app.config['SESSION_COOKIE_HTTPONLY'] = True
app.config['SESSION_COOKIE_SAMESITE'] = 'Strict'
app.config['SESSION_COOKIE_MAX_AGE'] = 3600
app.config['SESSION_COOKIE_SECURE'] = os.getenv(
    'SESSION_COOKIE_SECURE', '0' if os.getenv("HOST_IP", "127.0.0.1") in ("localhost", "127.0.0.1") else '1'
) != '0'

app.register_blueprint(router.bp)


@app.route('/favicon.ico', methods=['GET'])
def favicon():
    return send_file('static/favicon.ico')


@app.route('/robots.txt', methods=['GET'])
def robots():
    return send_file('static/robots.txt')


@app.after_request
def add_security_headers(response):
    response.headers['X-Content-Type-Options'] = 'nosniff'
    response.headers['X-Frame-Options'] = 'SAMEORIGIN'
    response.headers['Strict-Transport-Security'] = 'max-age=31536000; includeSubDomains; preload'
    # response.headers['Content-Security-Policy'] = (
    #     "default-src 'self';"
    #     "script-src 'self';"
    #     "style-src 'self';"
    #     "img-src 'self' data:;"
    #     "font-src 'self';"
    #     "object-src 'none';"
    #     "base-uri 'self';"
    #     "form-action 'self';"
    # )
    response.headers['Referrer-Policy'] = 'strict-origin-when-cross-origin'

    return response


@app.errorhandler(wtf_csrf.CSRFError)
def handle_csrf_error(e):
    return utils.ResultDTO(400, e).to_response()

@app.errorhandler(ProviderError)
def handle_provider_error(error):
    return utils.ResultDTO(error.status, str(error)).to_response()


@app.errorhandler(Exception)
def handle_exception(e):
    if hasattr(e, 'code'):
        return utils.ResultDTO(e.code, str(e)).to_response()
    app.logger.exception("BITMS request failed")
    return utils.ResultDTO(500, '서버에서 요청을 처리하지 못했습니다.').to_response()


if __name__ == '__main__':
    socketio.init_app(app)
    socketio.run(app, host=os.getenv("HOST_IP", "127.0.0.1"), port=int(
        os.getenv("HOST_PORT", "5000")), debug=False, allow_unsafe_werkzeug=True)
