"""
==============================================================================
__init__.py (kitting_motion)
B 파트 모션 패키지다. FR5와 PGEA 그리퍼를 Command Server로 움직인다.

[모듈] node.py         액션·서비스 서버 (rclpy)
       robot_io.py     Command Server 명령 문자열과 응답 해석 (이 파일에서만)
       state_bridge.py /nonrt_state_data → /joint_states, /robot/status, 오류 판별
       pose_conv.py    m·rad ↔ mm·deg 변환과 잡는 방향 선택 (이 파일에서만)
       motions.py      GoPose·Pick·Place 단계 순서와 도착 확인
       gripper.py      위치 % ↔ 간격, GripState 판정
       reach.py        MoveIt 2 IK·충돌 사전 확인
       config.py       cell.yaml·gripper.yaml 등 설정 읽기
       codes.py        kitting_interfaces 상수의 순수 Python 거울
[근거] D09 2.2 (내부 모듈), D05 4절
==============================================================================
"""
