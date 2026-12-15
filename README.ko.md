<div align="center">

# Tack

**티켓, 검증 기록, 에이전트 인계를 위한 로컬 도구**

[English](README.md) · **한국어**

[빠른 시작](#빠른-시작) · [작업 보드](#작업-보드) · [QA 보고서](#qa-케이스와-실행-보고서) · [프로젝트와 데이터](#프로젝트와-데이터) · [업데이트](#업데이트)

</div>

Tack은 티켓, 결정, 검증 근거, 세션 체크포인트를 프로젝트별 SQLite에 저장합니다. 다른 세션에서도 같은 티켓을 열어 완료 기준, 선행 작업, 다음 할 일을 확인할 수 있습니다. 에이전트는 평소 쓰는 터미널이나 앱에서 시작하고, Tack에서 실제 작업과 세션을 연결합니다.

## 빠른 시작

macOS, Linux 또는 WSL에서 Node.js 18+, Python 3.11+, Git이 필요합니다. 설치 후 CLI와 대시보드는 Python 표준 라이브러리로 실행됩니다.

```sh
npx --yes github:Linternas/tack setup

cd /path/to/project
tack init
tack task add '로그인 오류 수정' --queue issue --page /login
tack status
tack dashboard --port 8788
```

대시보드는 로컬 주소에서 열립니다. CLI 기록·조회는 서버를 종료한 뒤에도 사용할 수 있습니다. [Tack 대시보드 열기](http://127.0.0.1:8788)

Autonomy 저장소에서 `python3 -m autonomy install`을 한 번 실행하고 `tack dashboard`를 다시 시작하면 **Autonomy 전체**에서 프로젝트를 연결하고 전환할 수 있습니다. 기존 로컬 DB는 Autonomy 저장소에서 `python3 -m autonomy --workspace /기존/작업폴더 connect`로 연결합니다. 다른 프로젝트로 이동해도 폴더별 워커가 계속 실행됩니다. [통합 워크스페이스](http://127.0.0.1:8788/autonomy/)

### macOS에서 Dock으로 실행하기

Tack CLI와 Xcode Command Line Tools가 설치된 Mac에서 기본으로 열 프로젝트 폴더로 이동한 뒤 `tack app install`을 실행합니다. `~/Applications/Tack.app`을 빌드하고 Dock에 추가합니다. 포트는 `--port 8788`로 지정하며 `--no-dock`을 사용하면 Dock 추가를 생략합니다.

Dock 아이콘을 누르면 기존 로컬 Tack 서버를 확인하고 필요할 때 서버를 시작해 별도 창을 엽니다. ⌘W로 창을 닫은 뒤 아이콘을 다시 누르면 창이 열립니다. ⌘Q는 앱이 시작한 서버도 종료합니다. 터미널에서 먼저 실행한 서버는 계속 동작합니다. 로그인 자동 실행은 등록하지 않습니다.

백엔드는 실행 시 설치된 Tack CLI를 사용합니다. 런처 자체를 업데이트하거나 기본 폴더와 포트를 바꾸려면 앱 종료 후 `tack app install`을 다시 실행하세요.

### 작업을 다음 세션으로 이어가기

```sh
tack search '로그인 오류'
tack resume TASK_ID
tack bind ACTUAL_THREAD_ID TASK_ID
tack record add TASK_ID --kind verification --text '로그인 오류 재현 및 관련 테스트 통과'
tack checkpoint TASK_ID --json /tmp/checkpoint.json
```

체크포인트에는 다음 세션에 필요한 현재 목표, 결정, 변경 파일, 검증 결과, 다음 행동을 남깁니다. 진행 중인 세션의 체크포인트를 갱신할 때는 `--session RUN_ID`와 기존 세션의 최신 `version`을 사용합니다.

```json
{
  "goal": "로그인 오류 수정",
  "decisions": "기존 입력 검증 규칙을 적용",
  "changed_files": "src/login.ts",
  "verification": "로그인 단위 테스트 통과",
  "blockers": "",
  "next_action": "실제 화면에서 실패 안내 확인",
  "status": "active"
}
```

기본 검색과 조회는 짧은 요약을 반환합니다. `tack status`는 전체 집계와 함께 최근 티켓과 세션을 각각 최대 3건 표시합니다. `--limit`과 `--offset`으로 다른 범위를 조회할 수 있습니다. 결정을 내리거나 작업을 시작하기 전에 해당 티켓의 상세 근거를 읽습니다.

```sh
tack record list TASK_ID --kind verification
tack record show RECORD_ID
tack task show TASK_ID --section acceptance --full
tack search '로그인' --all-projects
```

### 에이전트 기록 방식

설치 프로그램은 전역 `AGENTS.md` 관리 블록에 짧은 Tack 사용 절차를 넣고, 작업 관계·검증 근거·복구·체크포인트를 다루는 `handoff-state` 스킬을 설치합니다. 지원되는 환경에서 Codex 훅을 신뢰한 뒤 `tack doctor`로 이벤트 수신을 확인하세요. 판단, 검증 결과와 티켓 완료는 작업 세션이 명시적으로 기록합니다. 세션 종료와 티켓 완료는 각각의 상태로 남깁니다.

## 작업 보드

| 화면 | 할 수 있는 일 |
| --- | --- |
| 작업 보드 | 티켓 목록과 문서 읽기, 상태 필터와 검색, 완료·보관 기록, API 요청 필터, 작업 관계 조회 |
| 노트 | 프로젝트의 아이디어와 참고 기록을 검색하고 편집 |
| 작업 재개·세션 | 티켓과 연결된 체크포인트 및 종료 세션 조회 |
| QA 워크플로우 | QA 케이스 관리와 실행 보고서 조회 |
| 실행 이력 | 과거 목표, 역할 실행, 직접 실행한 Codex 세션 기록과 수집된 사용량 조회 |
| 보관 문서 | 이관한 문서 원문 및 참조 링크 조회 |
| 전체 프로젝트 | 등록 프로젝트 조회와 보관·복원 |

티켓 행을 누르면 오른쪽 드로어에서 다음 할 일, 검증과 근거를 읽을 수 있습니다. 드로어 바깥을 클릭하거나 **목록으로**를 누르면 닫힙니다. 좁은 화면에서는 상세가 전체 화면으로 열립니다. 현재 대시보드 URL을 복사하면 선택한 티켓을 다시 열 수 있습니다.

티켓의 상태는 `todo`, `in_progress`, `issue`, `qa`, `waiting`, `done`입니다. API 요청 표식과 보관 여부는 상태와 별도로 저장합니다. 완료 처리에는 해결 근거가 필요하고, QA 완료에는 실제 실행 결과와 판정이 필요합니다.

- **태그.** 티켓 편집에서 태그를 쉼표로 구분해 입력하고, 목록의 태그 필터에서 선택합니다. 예를 들어 `BE API 수정 요청` 태그로 문제·대기에 흩어진 백엔드 수정 요청을 모아 볼 수 있습니다.
- **빠른 필터**는 티켓 목록의 **필터 설정**에서 관리합니다. 프로젝트마다 태그를 최대 20개까지 고정하고 표시 이름을 지정하거나 API 요청·외부 요청 완료 필터를 숨길 수 있습니다. 고정 태그는 상태와 함께 선택할 수 있고 새 티켓에 자동 입력됩니다. 필터를 지워도 티켓에 붙인 태그는 유지됩니다. 표시 이름을 바꾸려면 `tack filter pin "Linear Triage" --label "Triage"`를 사용합니다. `tack filter unpin "Linear Triage"`는 고정만 해제합니다.
- **외부 이슈 URL.** 다른 트래커에 등록한 이슈의 HTTPS 링크를 저장합니다. Tack은 링크를 로컬에 보관하고, 티켓 상세에 표시하며, **외부 요청 완료** 필터에 포함합니다. 이슈 생성과 수정은 해당 트래커에서 진행합니다. 링크를 비우면 표시가 해제됩니다.
- **보관함.** 문제·대기 목록이나 티켓 상세에서 티켓을 보관합니다. 보관 티켓은 **보관함**에서 확인합니다. 상태별 집계와 미완료·완료·전체 목록은 보관하지 않은 티켓을 표시합니다. 보관함 칩을 다시 누르면 이전 목록으로 돌아갑니다. 보관을 해제하면 원래 상태로 돌아갑니다. 예전 방식으로 보관한 티켓은 변경 이력에서 마지막 상태를 읽고, 확인할 수 없으면 기존 분류에 따라 QA 또는 문제에 표시합니다.

```sh
tack status --queue in_progress,todo --limit 10
tack status --api-only --all
tack filter list
tack filter pin "Linear Triage"
tack task add "접수한 오류 확인" --queue issue --tag "Linear Triage"
tack status --tag 'BE API 수정 요청'
tack status --external-requested
tack status --queue archived
tack task add '오류 상태 회귀 검증' --parent PARENT_ID --queue qa --page /login
tack task relations TASK_ID
```

**설정 → 화면 테마**에서 흑백 **문서** 또는 어두운 **클래식**을 선택할 수 있습니다. 브라우저가 대시보드 전체에 적용할 테마를 기억합니다.

### 근거 문서와 코드 지도

티켓의 **근거 문서·티켓**에 저장소 상대 경로, 허용한 외부 절대 경로, `archive:DOC_ID` 또는 HTTPS 링크를 넣을 수 있습니다. Markdown은 제목·목록·표·코드 블록을 렌더링합니다. HTML 미리보기는 격리된 프레임에서 문서 자체의 서식을 표시하고 스크립트와 외부 리소스 로드를 제한합니다.

저장소 파일은 등록한 근거 경로 아래에서 조회합니다. `--source-root`를 지정하면 허용 목록을 교체하므로 계속 쓸 경로를 모두 전달합니다.

```sh
tack init --source-root docs --source-root src
tack document import docs/spec.md --kind work
tack document show DOC_ID
```

저장소 밖에 원본을 둔 경우, 해당 프로젝트에서 파일이나 필요한 폴더를 한 번 허용하고 티켓에 그 파일의 **절대 경로**를 저장합니다. 기존 저장소 안의 허용 목록과 별도로 적용됩니다.

```sh
tack document allow "$HOME/Downloads/openapi.yaml"
tack document allow "$HOME/Downloads/api-specs" --directory
tack document allowed
tack document revoke "$HOME/Downloads/openapi.yaml"
```

티켓의 **코드 영향 범위 · 화면 흐름**에서는 코드 항목과 화면 분기를 양방향으로 선택할 수 있습니다. **관계 표와 파일 근거**에는 표시 중인 항목의 파일과 줄 번호가 나옵니다. 저장 기준과 현재 작업본이 달라졌으면 지도에 표시합니다.

```sh
tack map set TASK_ID --json /tmp/task-map.json
tack map show TASK_ID
```

지도 JSON에는 마지막 저장 `version`(첫 저장은 `0`), 기준 Git 커밋의 전체 SHA인 `revision`, 코드 항목 `nodes`, 관계 `edges`, 화면 분기 `flows`를 넣습니다. 분기의 `node_ids`에 확인한 코드 항목 ID를 적으면 화면과 코드가 연결됩니다. 아래 커밋과 파일은 실제 근거로 바꿉니다.

```json
{
  "version": 0,
  "revision": "0000000000000000000000000000000000000000",
  "nodes": [
    {"id": "screen", "kind": "route", "label": "요청 목록", "ref": {"path": "src/requests/page.tsx", "line": 12}},
    {"id": "query", "kind": "hook", "label": "useRequests", "ref": {"path": "src/requests/queries.ts", "line": 26}}
  ],
  "edges": [{"from": "screen", "to": "query", "label": "목록 조회"}],
  "flows": [
    {"step": "목록 진입", "condition": "응답에 행이 없음", "outcome": "빈 상태 표시", "kind": "code", "node_ids": ["screen", "query"], "ref": {"path": "src/requests/page.tsx", "line": 34}}
  ]
}
```

## QA 케이스와 실행 보고서

**QA 워크플로우**를 열면 **실행 보고서**가 먼저 표시됩니다. **케이스** 탭에서 케이스를 관리하고, 수동 확인이 필요한 티켓은 작업 보드의 **QA** 목록에서 확인합니다. 케이스를 티켓에 연결하면 티켓 상세에서 관련 케이스 및 최근 결과를 볼 수 있습니다. 수동 케이스는 Tack에서 편집하고, 외부 케이스는 원본에서 변경한 뒤 새 버전을 가져옵니다.

테스트는 프로젝트에서 실행합니다. 실행 결과를 Tack의 QA JSON 형식으로 변환한 뒤 대상 프로젝트에 가져옵니다. 입력은 `schemaVersion: 1`과 `run`, `cases`, `results`를 사용합니다.

```sh
tack --workspace /path/to/project qa import /path/to/tack-qa.json
# 검사한 캡처 사본을 보존할 때는 첫 가져오기에 지정합니다.
tack --workspace /path/to/project qa import /path/to/tack-qa.json --evidence-root /path/to/project
tack --workspace /path/to/project qa runs
tack --workspace /path/to/project qa report RUN_ID --detail
```

가져오기는 티켓의 생성이나 완료 처리와 별개입니다. 동일한 프로젝트·`runId`에 같은 내용을 다시 가져오면 집계는 그대로 유지됩니다. 같은 ID에 다른 내용을 넣으면 충돌로 처리되고, 당시 케이스 버전과 기대값은 실행 기록에 남습니다.

간략 보고서의 그리드는 업무 영역별 판정 건수를 보여 줍니다. 건수를 누르면 해당 영역과 판정으로 필터링한 상세 결과가 열립니다. API·브라우저·디자인과 mock·real은 화면 필터로 구분합니다. 상세 결과에서 당시 기대값, 실패 지점, 건너뜀·미선택·미실행, 검토 대기, 재시도와 근거를 확인할 수 있습니다. 캡처나 모델 판독만 있는 디자인 결과는 `review_pending`으로 가져옵니다.

새로 가져올 케이스에 확인한 업무 영역이 있으면 `area`를 지정합니다. 이미 가져온 케이스의 영역을 입력하려면 실행의 정확한 케이스 ID와 당시 버전으로 연결합니다. 영역 정보가 없는 케이스는 **미분류** 행에 표시됩니다.

```sh
# classifications.json 예 — [{"caseId":"settings.notifications.save","caseVersion":"1","area":"설정"}]
tack qa classify RUN_ID classifications.json
tack qa report RUN_ID --detail --area '설정' --status passed
```

캡처 사본이 필요하면 처음 가져올 때 `--evidence-root`를 지정하고 이미지에 계정 정보나 개인정보가 포함되어 있는지 확인하세요. 근거 루트 아래의 PNG·JPEG·WebP만 프로젝트 DB에 사본을 저장합니다(파일당 5 MiB, 가져오기당 128 MiB). 사본을 만들 수 없는 캡처와 인증 정보가 들어갈 수 있는 trace는 근거 참조만 표시합니다.

## 실행 이력

예전 버전에서 저장한 목표와 역할·세션 실행은 기존 프로젝트 DB에 남습니다. **실행 이력** 화면에서 저장 당시의 상태와 연결된 티켓, 남겨진 실행 근거를 읽을 수 있습니다. 상태와 시간은 저장된 기록을 기준으로 표시합니다.

수집된 입력·캐시 입력·출력 토큰과 실행 소요 시간은 같은 화면 또는 `tack usage --full`에서 조회합니다. 누락된 사용량은 미수집으로 표시하고, 캐시 입력은 입력 토큰의 일부로 집계합니다.

## 프로젝트와 데이터

기본 데이터 경로는 `~/.local/share/agent-work`입니다. 전역 설치가 관리하는 런타임은 `~/.local/lib/tack/releases/`에 저장됩니다. 제품 요구사항·API 계약·설계처럼 계속 참조할 문서는 프로젝트 저장소에 둡니다.

같은 프로젝트를 새 폴더에서 이어서 작업할 때 기존 프로젝트 ID로 연결하면 티켓과 세션을 공유합니다. 대시보드를 띄운 폴더가 시작 프로젝트의 근거 경로와 워크트리 목록을 조회하는 기준입니다.

```sh
tack projects
tack --workspace /path/to/new-checkout init --link EXISTING_PROJECT_UUID
tack --workspace /path/to/new-checkout project show
tack --workspace /path/to/new-checkout dashboard --port 8788
```

프로젝트 선택 옆의 **워크트리**에서 브랜치, 미커밋·미푸시 건수와 최근 활동을 봅니다. 워크트리를 삭제할 때는 실행 중인 세션과 로컬 변경을 확인하고, 삭제를 별도로 확인합니다.

`tack backup`으로 현재 프로젝트 DB의 SQLite 백업을 만들 수 있습니다. 전체 프로젝트 화면의 **보관**은 기록을 유지한 채 읽기 전용으로 전환합니다. **복원**으로 다시 편집할 수 있습니다. 영구 삭제는 별도 확인 후 선택한 프로젝트의 Tack 기록을 삭제하는 기능입니다.

## 업데이트

```sh
tack update
```

이미 설치한 전역 Tack을 업데이트하고 쓰던 프로젝트 ID와 DB를 이어서 사용합니다. 업데이트 후 대시보드를 다시 열면 새 런타임이 적용됩니다. 이전 버전에서 전환할 때는 새 배포본의 업데이트 명령을 한 번 사용합니다.

```sh
npx --yes github:Linternas/tack update

# 새 코드가 있는 로컬 Tack 저장소에서
node bin/tack.cjs update --source .
```

기존 관리형 프로젝트 실행기는 업데이트에서 백업 후 비활성화됩니다. 실행 중인 작업이 있거나 사용자 지정 실행기가 있는 경로는 업데이트 결과에서 별도로 확인할 수 있습니다. 기존 티켓·세션·목표·실행 기록은 같은 DB에서 계속 조회합니다.

## 개발 검증

```sh
python3 -m unittest discover -s tests -p 'test_*.py'
AGENT_WORK_JSDOM_ROOT=/path/to/project-with-jest-environment-jsdom node --test tests/*.cjs
```

Python 테스트 중 일부는 로컬 루프백 포트를 사용합니다. 브라우저 DOM 테스트에는 `jest-environment-jsdom`이 설치된 경로를 지정합니다.
