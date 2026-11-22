# 브랜치 · PR 규칙

> 팀 MakingRobot이 합의한 Git 작업 규칙. 이 문서가 원본이며, 바꾸려면 5절 절차를 따른다.
> 이 규칙은 `.githooks/`가 로컬에서 강제한다 — 클론 후 1회 `git config core.hooksPath .githooks` 실행 (Git Bash에서는 `bash scripts/setup-git-hooks.sh`도 된다).

## 1. 브랜치

| 브랜치 | 머지 방향 | 용도 |
|---|---|---|
| `main` | ← `develop` | 마일스톤을 통과한 상태만. 머지 후 태그 |
| `develop` | ← 작업 브랜치 | 통합 브랜치 |
| `feature/<scope>-<기능>` | → `develop` | 기능 개발 (`feature/interfaces-type`) |
| `fix/<scope>-<내용>` | → `develop` | 버그 수정 (`fix/motion-gripper-timeout`) |
| `docs/<내용>` | → `develop` | 문서 |
| `chore/<내용>` | → `develop` | 설정·빌드 |
| `test/<내용>` | → `develop` | 시험·측정 |

- **`main`, `develop`에 직접 커밋하지 않는다** (pre-commit 훅이 막는다).
- 브랜치 이름은 영문 소문자 + 하이픈. `<scope>`는 아래 scope 목록 중 하나.
- 커밋 메시지는 정해진 형식 없이, 무엇을 했는지 알 수 있게 한글로 쓴다.
- 작업 시작 전: `git switch develop && git pull && git switch -c feature/<scope>-<기능>`

### scope 목록

브랜치 이름의 `<scope>`에 쓰는 목록이다.

| scope | 대상 | 주 담당 (리뷰·문의) |
|---|---|---|
| `interfaces` | 공용 메시지 정의 (`kitting_interfaces`) | C |
| `task` | 작업 흐름 (`kitting_task_manager`) | C |
| `fake` | 가짜 노드 (`kitting_fake`) | C |
| `vision` | 비전 (`kitting_vision`) | A |
| `motion` | 모션 (`kitting_motion`) | B |
| `webcam` | 고정 웹캠 (`kitting_webcam`) | D |
| `dashboard` | 화면·기록 (`kitting_dashboard`, recorder 포함) | D |
| `bringup` | launch·config (`kitting_bringup`) | 공동 |

- 주 담당은 리뷰와 문의를 맡는다. 패키지는 한 사람만 고치는 곳이 아니며, 필요한 파트가 함께 고친다.
- 설정 yaml은 모두 `kitting_bringup/config`에 둔다. 각 파일은 값과 관련된 파트가 고친다 (11/23 확정).

## 2. PR

| 구간 | 셀프 머지 | 조건 |
|---|---|---|
| 작업 브랜치 → `develop` | 허용 | PR 필수, 템플릿 체크리스트 완료, `colcon build`와 실행 확인 후 |
| `develop` → `main` | — | 마일스톤 통과 때만, 머지 직후 태그 |

- **PR 하나 = 작업 하나**.
- PR 올리기 전 `develop`을 받아 충돌을 먼저 해결한다: `git pull origin develop`
- 머지 후 동작이 깨지면 고치기보다 **revert 먼저**. develop은 항상 실행 가능해야 한다.
- 공용 메시지 정의·토픽 이름을 바꾸거나, 설정 yaml의 키를 더하거나 빼거나 이름·단위를 바꾸는 PR은 **4명 모두에게 알린다**. 메시지 정의를 바꿨다면 통신 인터페이스 명세서(D07)에도 반영한다.
- 설정 yaml의 값만 바꾸는 PR은 따로 알리지 않는다. 대신 그 키 바로 위에 `[이력]` 줄을 남긴다 (CONVENTIONS 3절).

## 3. 태그

요구사항 명세서(D03)의 마일스톤 기준이다. 문서 버전(v0.5 등)과 헷갈리지 않게 마일스톤 이름으로 붙인다.

| 태그 | 시점 | 기준 |
|---|---|---|
| `setup` | 11/19 | 저장소 세팅 |
| `m2` | 11/24 | 단일 품목 |
| `m3` | 11/25 | 주문 1건 |
| `m4` | 11/27 | 검사·복구·기록 |
| `m5` | 12/01 | 시연 준비 |
| `final` | 12/03 | 발표 |

- 12/02 기능 동결 뒤에는 버그 수정만 머지한다.

## 4. Git 훅

| 훅 | 하는 일 |
|---|---|
| `pre-commit` | main/develop 직접 커밋 거부 · 빌드 산출물(`build/`, `install/`, `log/`) 차단 · 10 MB 초과 파일 차단 · 브랜치명 경고 |

- 커밋 메시지 형식은 정하지 않으므로 `commit-msg` 훅은 쓰지 않는다.

## 5. 규칙 변경

1. 무엇을, 왜 지금 바꾸는지 한 줄로 단톡에 제안한다.
2. 그 이름을 쓰는 코드·launch·문서·훅을 모두 찾는다.
3. 코드와 이 문서, 훅을 **같은 PR**에서 고친다.
