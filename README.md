# BITMS

## 로컬 실행

1. `everline_server` 프로젝트에서 가상환경에 의존성을 설치합니다. 환경변수 `HOST_IP=127.0.0.1`, `HOST_PORT=18081`을 설정하고 `python app.py`를 실행합니다.
2. BITMS 폴더에서 별도 가상환경을 만들고 `python -m pip install -r requirements.txt`를 실행합니다. `.env`가 없을 때만 `.env.example`을 복사해 설정합니다.
3. BITMS에서 `python app.py`를 실행한 다음 [관리 화면](http://127.0.0.1:5000/)을 엽니다. 최초 설정은 외부에 공개하기 전에 로컬에서 마칩니다.
4. 최초 아이디와 비밀번호를 입력하면 최고관리자로 로그인됩니다. 단일 비밀번호를 쓰던 DB는 이전 관리 비밀번호를 확인합니다. **관리자 계정 발급 및 조회**에서 추가한 계정도 같은 기능을 모두 사용합니다.
5. **단말기 관리**에서 발급한 토큰을 해당 BITP의 `BITMS_TOKEN`에 설정합니다. **단말기 화면 관리**에서 프리셋을 추가하고 순서, 값, 표시 시간과 활성 상태를 저장합니다. 빈 단말기에서는 **고진역입구 샘플 4개 추가**를 누르면 버스, 날씨, 에버라인, 텍스트 순서로 등록됩니다. BITP는 시작 시 활성 화면을 순서대로 받아 재생하며 실행 중에도 설정을 갱신합니다.

## 서버 환경변수

| 이름 | 설정 |
| --- | --- |
| `SECRET_KEY` | 재시작해도 유지할 긴 임의의 값. 운영 HTTPS에서는 `SESSION_COOKIE_SECURE=1`을 사용합니다. |
| `DATA_GO_KR_SERVICEKEY` | 경기도 버스 정류소·노선·도착정보 v2, 기상청 단기예보, 에어코리아 대기오염정보를 신청한 공공데이터포털 인증키 |
| `AIRKOREA_STATION` | 대기질 측정소 이름. 기본값은 김량장동입니다. |
| `EVERLINE_API_SERVER` | 에버라인 서버 주소. 로컬 예시는 `http://127.0.0.1:18081`입니다. Docker에서는 컨테이너에서 접근 가능한 주소를 사용합니다. |
| `GOOGLE_TTS_API_KEY` | [Cloud Text-to-Speech API](https://console.cloud.google.com/apis/library/texttospeech.googleapis.com)에 사용을 제한한 API 키 |
| `GOOGLE_TTS_VOICE` | 기본 한국어 음성은 `ko-KR-Neural2-A`입니다. |
| `GOOGLE_TTS_DAILY_CHARS` | 한국 시간 기준 하루 합성 요청 글자 수 한도. 기본 25,000자이며 태그와 실패 요청을 포함합니다. 0이면 기존 캐시만 사용합니다. |

`.env`와 DB는 Git에 올리지 않습니다. 설정을 바꾸면 BITMS를 다시 시작합니다. 기존 DB는 시작 전에 백업해 두세요.

## 단말기 요청

단말기는 `Authorization: Bearer <단말기 토큰>` 헤더를 사용합니다. `GET /api/terminal/screen_preset`은 활성 화면을 순서대로 반환합니다. 버스와 날씨는 정류소 ID, 에버라인은 역 코드로 조회합니다.

버스 도착 화면의 **값2**에 방면이나 부가명을 괄호 없이 입력하면 BITP가 정류소 번호 뒤에 괄호로 표시합니다. 음성은 정류소 이름 다음에 같은 값을 읽고, 빈 값은 생략합니다.

`POST /api/tts/arrival`에 `{"routes":["66","66-4"],"screenId":1}`을 보내면 BITMS가 해당 단말기의 활성 화면에서 정류소 ID와 값2를 확인한 다음 Google에서 합성한 WAV를 반환합니다. `screenId`는 `/api/terminal/screen_preset`에서 받은 각 화면의 `id`입니다. 한 번에 최대 4개 노선을 받으며, 같은 합성 요청은 최근 256건까지 DB에서 재사용합니다. 서버 한도는 이 BITMS 인스턴스의 요청을 제어합니다. 전체 결제 계정의 다른 사용량과 [Google 요금](https://cloud.google.com/text-to-speech/pricing)은 별도로 확인해야 합니다.

테스트는 `python -m unittest discover -s tests -v`로 실행합니다. 테스트용 DB와 모의 응답을 사용합니다.
