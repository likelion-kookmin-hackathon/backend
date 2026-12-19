"""Swagger(/docs) 화면 설정: 소개 문서, 태그 순서·설명, 화면 옵션.

엔드포인트별 요약은 각 라우터의 summary=, 설명은 함수 docstring에 있다.
"""

API_DESCRIPTION = """
아래 태그(1~5, 시연 순서)를 펼쳐 API를 고르고 **Execute**를 누르면 바로 호출된다. 요청 본문에는 데모용 예시 값이 미리 채워져 있고, 응답 아래에 걸린 시간이 표시된다.

### 공통 규칙
| 항목 | 규칙 |
| --- | --- |
| 인증 | 선택. 구글 로그인(Supabase) access token을 `Authorization: Bearer <token>`으로 보내면 그 사용자 기준. **토큰이 없으면 데모 사용자(정하은)**. 시연용 테스트 계정으로 로그인해도 데모 사용자. 잘못된 토큰은 401 |
| 일시 | ISO 8601 + 시간대 (`2026-12-26T23:59:00+09:00`). 응답은 항상 `+09:00` |
| 시각 | 요청 `HH:MM`, 응답 `HH:MM:SS` |
| 요일 | `0=일, 1=월 … 6=토` (FullCalendar와 같음) |
| 작업 시간 | 15분 단위 |
| 현재 시각 | 서버가 정한다. 화면의 "오늘"은 `GET /dashboard`의 `now`를 쓴다. 데모 사용자(토큰 없음, 또는 시연용 테스트 계정)는 2026-12-14(월) 18:00 고정, 그 밖의 로그인 사용자는 실제 시각 |
| 에러 | 404·409는 `{"detail": "한국어 메시지"}`, 422는 `detail`이 문자열 또는 배열(`detail[0].msg`) |

### 주의
- 쿼리스트링의 일시는 `+`가 공백으로 바뀌므로 **`encodeURIComponent`로 감싸서** 보낸다 (`GET /blocks`)
- Claude를 부르는 요청(공지 추출, 과제 등록, 대시보드 첫 로딩, 복구 제안, 긴급 모드)은 처음 **2~10초** 걸린다. 같은 입력은 캐시로 즉시 응답한다. AI가 실패해도 규칙 기반 결과로 응답한다
- 과제를 등록한 뒤 **`POST /plan`을 불러야** 캘린더에 블록이 생긴다
- 로그인 사용자로 시험하려면 오른쪽 위 **Authorize**에 access token을 넣는다

### 시연 흐름과 호출 순서
1. 설문 `POST /survey`
2. 시간표 `POST /fixed-events` → 공지 추출 `POST /assignments/parse` → 등록 `POST /assignments`
3. 계획 `POST /plan` → 분배 방식 변경 `PATCH /assignments/{id}`
4. 대시보드 `GET /dashboard` (홈 숫자·브리핑 포함), 캘린더 브리핑 `GET /briefing`
5. 계획 붕괴 `POST /blocks/{id}/missed`, 조모임 `POST /fixed-events` → 복구 제안
6. 복구 수락 `POST /plan/accept`
7. 긴급 모드 `POST /assignments/{id}/emergency` → `POST /plan/accept`
8. 완료 `POST /blocks/{id}/done` → 피드백 `POST /feedback` → 리포트 `GET /report`
"""

# Swagger에 보이는 순서 = 시연 흐름 순서
OPENAPI_TAGS = [
    {"name": "1. 사용자·설문", "description": "온보딩 설문으로 성향 유형을 정하고, 개인 설정을 바꾼다 (기능 ①)"},
    {"name": "2. 시간표", "description": "수업·알바 같은 고정 일정. 매주 반복(`day_of_week`) 또는 하루만(`date`) (기능 ⑩)"},
    {"name": "3. 과제·작업", "description": "공지 붙여넣기 → 확인 폼 → 등록, 하위 작업 수정, 긴급 모드 (기능 ⑧ ② ⑦)"},
    {"name": "4. 플래닝·대시보드", "description": "일정 생성, 복구 제안 수락·취소, 캘린더 블록, 대시보드 (기능 ③ ④)"},
    {"name": "5. 실행·피드백", "description": "완료 / 못 했어요, 완료 후 피드백, 리포트 카드 (기능 ⑤ ⑥ ⑨)"},
    {"name": "기타", "description": "서버 상태 확인"},
]

SWAGGER_UI_PARAMETERS = {
    "docExpansion": "list",          # 태그는 펼치고 각 API는 접어서 목록처럼
    "defaultModelsExpandDepth": 0,   # 맨 아래 Schemas 목록은 접기
    "defaultModelExpandDepth": 3,    # 응답 예시의 중첩 객체는 펼쳐 보이기
    "displayRequestDuration": True,  # Execute 후 걸린 시간 표시 (LLM 지연 확인용)
    "tryItOutEnabled": True,         # Try it out 버튼 없이 바로 입력
    "filter": True,                  # 상단 검색창
}
