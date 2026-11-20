"""
==============================================================================
__init__.py (kitting_dashboard)
대시보드 서버 노드와 기록 노드의 파이썬 패키지다. 관리: D

[파일]
  노드 (rclpy 를 쓴다)
    node.py          kitting_dashboard: 토픽 구독, 서비스 호출 대행, 웹 서버 실행
    recorder.py      kitting_recorder : SQLite 와 보고서 파일, 검사 영상 저장
    web.py           HTTP·WebSocket 서버 (FastAPI). ROS 는 모른다
  순수 모듈 (rclpy 도 fastapi 도 쓰지 않는다. pytest 로 시험한다)
    codes.py         D07 상수의 거울과 이름 바꾸기
    timeutil.py      UTC 저장, 한국 시간 표시
    convert.py       메시지 → dict
    db.py            SQLite 표 다섯 개: 만들기, 넣기, 읽기
    stats.py         통계 SQL (성공률, 사이클 시간, 자동 복구율, 사례별 횟수)
    report_files.py  보고서 JSON·CSV 내용과 경로, 영상 저장 시점과 이름
    config.py        products.yaml, boxes.yaml 읽기
    texts.py         화면 문구 표 (D11 문구)
    order_form.py    주문 화면의 선택 제한 규칙
    ws_messages.py   WebSocket 요청 다듬기와 reply 만들기
    hub.py           브라우저들에 나눠 주기, 마지막 값 기억
    webfiles.py      화면 파일 폴더 찾기
  화면
    static/          index.html, style.css, js/*.js (빌드 도구 없음)
[근거] D05 7.1, D10 2.1·8절, D11, CONVENTIONS 3절 (판단 로직은 순수 모듈로 분리)
==============================================================================
"""
