# 협업 규칙

## 작업 흐름

1. **이슈 먼저**: 기능·버그·설계 결정은 이슈로 남긴다 (템플릿 사용)
2. **브랜치**: `main`에서 이슈 단위로 브랜치를 딴다
3. **PR**: 템플릿을 채우고 본문에 `Closes #이슈번호`를 적는다
4. **리뷰·CI 통과 후 머지**: 테스트(GitHub Actions)가 초록이어야 머지한다. 머지는 Squash merge

## 브랜치 이름

| 접두사 | 용도 | 예 |
| --- | --- | --- |
| `feat/` | 새 기능 | `feat/recovery-api` |
| `fix/` | 버그 수정 | `fix/risk-rounding` |
| `refactor/` | 동작 변화 없는 구조 개선 | `refactor/planner-board` |
| `docs/` | 문서 | `docs/readme-api` |
| `chore/` | 설정·의존성·시드 | `chore/ci` |
| `test/` | 테스트만 | `test/flow-scenario` |

## 커밋 메시지

```
<타입>: <무엇을 했는지 한 줄 요약>

<왜 바꿨는지, 필요하면 본문에>
```

- 타입: `feat` `fix` `refactor` `docs` `test` `chore`
- 요약은 한국어, 50자 안팎, 마침표 없이
- 예: `feat: 못 했어요 처리 시 복구 계획 제안 반환`

## 코드 규칙

- 현재 시각은 `app.clock.now()`로만 얻는다 (`DEMO_NOW` 고정이 깨지지 않게)
- 계산 로직은 `app/scheduler/`에 DB 없이 순수 함수로, 테스트를 함께 쓴다
- LLM 기능은 반드시 규칙 기반 대체 경로를 둔다 (`app/llm/features.py`)
- 비밀값(키, DB 주소)은 커밋하지 않는다. `.env.example`에는 이름만 적는다

## 로컬 확인

```bash
uv run pytest -q
```
