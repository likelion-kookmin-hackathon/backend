# Re:mind — Backend

> **Re:mind** — 계획이 틀어져도 마감은 지켜주는, 대학생 과제 전용 AI 마감 내비게이션

마감(목적지)까지 역산 계획(경로)을 짜고, 마감 위험도(도착 예정 시각)를 계속 보여 주고,
계획이 밀리면 남은 일정을 자동으로 다시 짠다(경로 재탐색).

**설계 원칙: LLM은 이해와 설명, 알고리즘은 계산과 배치.**
일정 배치·위험도·보정 계수·유형 분류는 매번 같은 결과를 내는 코드로, LLM은 과제 공지 추출·과제 세분화·긴급 모드 분류·설명 문장에만 쓴다.

## 기능

| # | 기능 | 담당 | 상태 |
| --- | --- | --- | --- |
| ① | 작업 성향 유형화 (설문 5문항 → 4유형 + 보조 유형) | 규칙 + LLM 설명 | ✅ |
| ② | 과제 세분화 (하위 작업 3~8개 + 예상 시간) | LLM | ✅ |
| ③ | 마감일 역산 플래닝 (EDF, 선호 시간대, 청크, 선행 작업, 유형별 분배) | 알고리즘 | ✅ |
| ④ | 마감 위험도 (여유율 → 안전/주의/위험 + 이유 한 문장) | 알고리즘 + LLM 설명 | ✅ |
| ⑤ | 자동 일정 복구 (못 했어요·새 일정 → 복구 제안 → 한 번에 수락) | 알고리즘 | ✅ |
| ⑥ | 긴급 마감 모드 (필수/축소/생략 분류 → 최소 제출 계획) | LLM + 알고리즘 | ✅ |
| ⑦ | 개인 소요 시간 보정 (k ← EMA, 유형별 리포트 카드) | 통계 | ✅ |
| ⑧ | 과제 공지 붙여넣기 (줄글 → 과제명·마감일·유형·요구사항) | LLM | ✅ |
| ⑩ | 시간표 수동 입력 (매주 반복 + 하루짜리 일정, 겹침 경고) | CRUD | ✅ |

LLM을 쓸 수 없을 때(키 없음, 네트워크 장애, 거절)는 모든 LLM 기능이 규칙 기반 결과로 대신 동작한다.

## 기술 스택

- Python 3.12, FastAPI, SQLAlchemy 2, Pydantic 2
- DB: Supabase(Postgres), 로컬·테스트는 SQLite
- LLM: Claude API (`anthropic` SDK, 구조화 출력)
- 패키지 관리: [uv](https://docs.astral.sh/uv/)

## 빠르게 실행하기

```bash
cp .env.example .env          # 처음 한 번
uv sync                       # 의존성 설치
uv run python -m app.seed     # (선택) 데모 데이터: 페르소나 '정하은'의 한 주
uv run uvicorn app.main:app --reload --port 8000
```

- API 문서(Swagger): http://localhost:8000/docs
- 데모 시나리오와 시각을 맞추려면 `.env`에 `DEMO_NOW=2026-12-14T18:00:00`

## 테스트

```bash
uv run pytest -q
```

메모리 SQLite와 `LLM_MODE=off`로 돌아가므로 DB 접속·API 키 없이 실행된다. PR마다 GitHub Actions에서 자동으로 돈다.
어떤 테스트도 실제 Claude API를 부르지 못하게 막혀 있다.

배포 DB와 같은 Postgres에서 돌려 보려면:

```bash
docker run -d --rm --name remind-pg -e POSTGRES_PASSWORD=localtest -e POSTGRES_DB=remind -p 55432:5432 postgres:17-alpine
TEST_DATABASE_URL=postgresql://postgres:localtest@localhost:55432/remind uv run pytest -q
docker stop remind-pg
```

## 환경변수

| 이름 | 설명 | 기본값 |
| --- | --- | --- |
| `DATABASE_URL` | DB 주소. Supabase가 주는 `postgresql://...`를 그대로 넣어도 된다 | `sqlite:///./dev.db` |
| `DEMO_NOW` | 데모 사용자(토큰 없는 요청)의 현재 시각 고정. 로그인 사용자는 항상 실제 시각 | 비움 = 실제 시각 |
| `ANTHROPIC_API_KEY` | Claude API 키 | 비움 = 규칙 기반 |
| `LLM_MODEL` | 사용할 모델 | `claude-opus-5-5` |
| `LLM_MODE` | `live` / `cache_only` / `off` | `live` |
| `LLM_CACHE_DIR` | LLM 응답 캐시 폴더 | `.llm_cache` |
| `CORS_ORIGINS` | 허용할 프론트 주소 (쉼표 구분) | `http://localhost:3000` |
| `CORS_ORIGIN_REGEX` | 주소가 바뀌는 미리보기 배포용 정규식 (예: `https://.*\.vercel\.app`) | 비움 |
| `SUPABASE_URL` | 구글 로그인 토큰 검증용 Supabase 프로젝트 주소 (`https://<ref>.supabase.co`) | 비움 = 로그인 꺼짐 |
| `SUPABASE_JWT_SECRET` | 예전 HS256 프로젝트일 때만. 새 프로젝트(ES256)는 비워 둔다 | 비움 |
| `AUTH_REQUIRED` | `true`면 토큰 없는 요청을 401로 막는다 | `false` = 토큰 없으면 데모 사용자 |
| `DEMO_ACCOUNT_EMAIL` | 시연용 테스트 계정 이메일. 이 계정으로 로그인하면 데모 사용자(시드 데이터)·`DEMO_NOW` 시각 | 비움 = 연결 안 함 |

## 로그인 (구글, Supabase Auth)

- 프론트가 Supabase로 구글 로그인을 하고, 받은 access token을 `Authorization: Bearer <token>`으로 보낸다
- 서버는 `SUPABASE_URL`의 공개키(JWKS)로 서명·만료·대상을 검증하고, 처음 보는 계정이면 사용자를 자동으로 만든다 (`auth_accounts` 테이블)
- **토큰이 없으면 데모 사용자(정하은)** 로 동작한다. 심사·시연은 로그인 없이 그대로 볼 수 있다. 토큰이 잘못되면 401
- `POST /demo/reset`은 데모 사용자 데이터만 다시 채운다. 로그인한 사용자의 데이터는 지우지 않는다
- 시계는 사용자별이다: 데모 사용자는 `DEMO_NOW` 고정, 로그인 사용자는 실제 시각 (`app/clock.py`의 `RealClockMiddleware`)
- **시연용 테스트 계정**: `DEMO_ACCOUNT_EMAIL`과 같은 이메일로 로그인하면 새 사용자를 만들지 않고 데모 사용자에 연결한다. 토큰이 있어도 `DEMO_NOW` 시각을 쓰므로 시드 데이터 그대로 시연할 수 있고, `POST /demo/reset`으로 되돌린 뒤 다시 로그인해도 다시 연결된다. 계정은 Supabase **Authentication → Users → Add user**에서 **Auto Confirm**을 켜고 만든다 (인증 메일 불필요)
- 온보딩의 캐릭터 성별·닉네임·학교·학과·학년·하루 작업 시간은 `PATCH /me`의 `gender`·`name`·`school`·`major`·`grade`·`daily_max_minutes`로 저장한다
- 설정 순서: Google Cloud에서 OAuth 클라이언트(웹) 생성 → Supabase **Authentication → Sign In / Providers → Google**에 클라이언트 ID·비밀번호 입력 → Supabase **URL Configuration**에 프론트 주소 추가 → Render에 `SUPABASE_URL`

## 배포 (Render + Supabase)

- 서버: https://remind-backend-4aw1.onrender.com (Swagger: `/docs`)
- 리전: Render·Supabase 모두 싱가포르

설정은 `render.yaml`(Render Blueprint)에 있다. main에 머지되면 자동 배포된다.

1. **Supabase**: 새 프로젝트(리전 **Singapore**, Render와 같은 곳) → 상단 **Connect** → **Direct** → Method **Session pooler** 주소 복사
   - 리전이 다르면 쿼리마다 대륙 간 왕복이 생겨 응답이 몇 초씩 느려진다 (주소의 `aws-…-ap-southeast-1`이 싱가포르)
   - DB 비밀번호는 영문·숫자로만 정한다. `@ # / ? % :`가 있으면 주소가 깨져 인증에 실패한다
   - Direct connection(`db.xxx.supabase.co`)은 IPv6 전용이라 Render에서 접속되지 않는다
2. **Render**: **New → Blueprint** → 이 레포 선택 → 값 입력
   - `DATABASE_URL`: 1의 주소 (`[YOUR-PASSWORD]`를 대괄호까지 지우고 실제 비밀번호로)
   - `ANTHROPIC_API_KEY`: Claude Console에서 만든 키
   - `CORS_ORIGINS`: 프론트 주소 (예: `http://localhost:3000,https://remind.vercel.app`)
   - `SUPABASE_URL`: 구글 로그인을 쓸 때 (`https://<ref>.supabase.co`)
3. **데모 데이터** (내 PC에서 한 번): `.env`의 `DATABASE_URL`을 Supabase 주소로 바꾸고
   ```bash
   DEMO_NOW=2026-12-14T18:00:00 uv run python -m app.seed --yes   # 배포 DB를 비우고 다시 채운다
   ```
4. 확인: `https://<서비스 이름>.onrender.com/health`, Swagger는 `/docs`

주의
- 테이블은 서버가 시작할 때 자동으로 만들고, 기존 테이블에 새로 생긴 nullable 컬럼도 자동으로 붙인다 (마이그레이션 도구 없음). DB에 접속하지 못하면 서버가 뜨지 않으므로, 배포 실패 시 로그에서 `password authentication failed` 등을 먼저 본다
- 파이썬 버전은 `.python-version`(3.12)으로 고정한다
- Render 무료 서버는 15분 동안 요청이 없으면 잠들고, 다음 첫 요청은 깨어나는 데 약 1분 걸린다
- 재배포·재시작하면 LLM 캐시(`.llm_cache/`)가 지워진다. 오프라인 재생(`cache_only`) 시연은 로컬 서버로 한다
- `LLM_MODE`는 Render 대시보드 Environment에서 바꾼다. 프론트 연동 중엔 `off`, AI 화면 확인·리허설 땐 `live`

## API 한눈에 보기

공통: JSON, 일시는 ISO 8601 `+09:00`, 요일은 `0=일 … 6=토`(FullCalendar와 같음), 인증 없음(데모 단일 사용자).
현재 시각·남은 시간은 서버가 계산한다. 상세 스키마는 `/docs`.

| 메서드 | 경로 | 설명 |
| --- | --- | --- |
| GET | `/health` | 상태 + 서버 기준 현재 시각 |
| GET · PATCH | `/me` | 사용자 설정 (수면·하루 최대 작업량 등) |
| POST | `/survey` | 성향 설문 → 유형·설정값·설명 |
| GET · POST | `/fixed-events` | 시간표 목록·추가 (추가 시 복구 제안) |
| PATCH · DELETE | `/fixed-events/{id}` | 시간표 수정·삭제 |
| POST | `/assignments/parse` | 공지 줄글 → 과제 정보 초안 (저장 안 함) |
| GET · POST | `/assignments` | 과제 목록·등록(+세분화) |
| GET · PATCH · DELETE | `/assignments/{id}` | 과제 상세·수정(분배 방식 변경 시 즉시 재계획)·삭제 |
| POST | `/assignments/{id}/emergency` | 긴급 모드 최소 제출 계획 제안 |
| PATCH · DELETE | `/tasks/{id}` | 하위 작업 수정·삭제 |
| POST | `/plan` | 전체 재계획 후 저장 |
| POST | `/plan/propose` | 재계획 미리보기 (제안만) |
| POST | `/plan/accept` · `/plan/discard` | 복구 제안 수락·버리기 |
| GET | `/blocks?start=&end=` | 캘린더 범위의 작업 블록 |
| POST | `/blocks/{id}/done` | 완료 + 실제 시간 → k 갱신 |
| POST | `/blocks/{id}/missed` | 못 했어요 → 복구 제안 |
| GET | `/dashboard` | 홈: 과제별 진행률·위험도, 오늘·이번 주 블록, 오늘 진행률·이번 주 요약·미확인 작업·브리핑 |
| GET | `/briefing` | 캘린더 위 AI 일정 브리핑 카드 (읽기만 함) |
| POST | `/feedback` | 완료 후 피드백 → 하루 작업량 조정 |
| GET | `/report` | 유형별 보정 계수 리포트 카드 |

## 핵심 알고리즘

**역산 플래닝** (`app/scheduler/planner.py`)
1. 가용 시간 = 전체 − 수면 − 고정 일정 − 못 했어요로 막힌 시간 (15분 슬롯)
2. 마감이 빠른 과제부터(EDF) 현재 시각부터 앞쪽으로, `마감 − 버퍼` 전까지 채운다
3. 같은 날 안에서는 선호 시간대 먼저, 청크 단위, 같은 작업 청크 사이 15분 휴식, 하루 최대 작업량 준수
4. 선행 작업이 끝난 뒤에만 다음 작업 배치
5. 유형별 모양: 균등(하루 상한) / 중간 마감(앞 50%는 기간 중간까지) / 수정 전용 시간 / 15분 첫 미션
6. 안 들어가면 버퍼 구간 사용 → 그래도 남으면 미배치로 보고

**마감 위험도** (`app/scheduler/risk.py`)

```
여유율 = (이 과제에 배정된 시간 + 마감 전 아무 과제에도 배정되지 않은 빈 시간) / (남은 예상 시간 × k)
```

- 1.3 이상 안전, 1.0~1.3 주의, 1.0 미만 위험
- 배치되지 못한 작업이 남아 있으면 위험 (계획이 깨진 상태를 드러내기 위해)

**보정 계수** (`app/services/tracking.py`): `k ← 0.7·k + 0.3·(실제 시간 / 예상 시간)`, 과제 유형별

## 폴더 구조

```
app/
  main.py            앱 생성, 라우터 등록, 테이블 생성
  config.py          환경변수
  clock.py           현재 시각 (DEMO_NOW 지원). 시각은 반드시 여기서 얻는다
  db.py              엔진·세션, KST 시간 타입
  models.py          테이블
  schemas.py         요청·응답 모델
  seed.py            데모 데이터
  routers/           API 엔드포인트
  services/          DB ↔ 스케줄러 연결, 유형·분배, 실행 기록
  scheduler/         DB와 무관한 순수 계산 (가용 시간, 플래닝, 위험도)
  llm/               Claude 호출, 캐시, 규칙 기반 대체
tests/               pytest
```

## 협업 규칙

브랜치·커밋·PR 규칙은 [CONTRIBUTING.md](CONTRIBUTING.md) 참고.
