"""
==============================================================================
kitting_fake
mode:=fake 에서 A·B·W와 Command Server를 대신하는 가짜 노드 패키지다. 주 담당: C

[모듈]
  순수 Python (rclpy 없이 pytest로 시험)
    fake_config.py  products·boxes·cell.yaml에서 가짜 노드가 쓸 값만 읽음
    scenario.py     시나리오 파일 읽기, 가짜 세계(자리 더미·상자 구멍·손) 상태
    injector.py     오류 주입: 사례 번호 → 어느 호출이 어떤 결과 코드를 낼지
  ROS 노드
    node_base.py        네 노드가 함께 쓰는 파라미터·설정 읽기·세계 이벤트
    fake_vision.py      A의 서비스 5종
    fake_webcam.py      W의 CheckHeldBlock
    fake_motion.py      B의 액션 3종, 서비스 4종, /robot/status, /joint_states
    fake_cmd_server.py  Command Server (B의 진짜 노드를 로봇 없이 돌릴 때)
[근거] D06 9절, D05 7.3, D03 FR-705
==============================================================================
"""
