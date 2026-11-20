"""
==============================================================================
__init__.py (kitting_webcam)
고정 웹캠(Logitech C920) 노드의 파이썬 패키지다. 관리: W (D 담당)

[파일]
  node.py        kitting_webcam 노드: 영상 발행, CheckHeldBlock 서비스 (rclpy)
  camera.py      웹캠 열기와 설정, BGR → HSV 변환 (cv2 를 쓰는 코드는 여기에만)
  held_block.py  든 블록의 색·크기 판정 (numpy 만. rclpy 와 cv2 없이 시험한다)
  config.py      webcam.yaml 읽기와 검사
[근거] D05 7.1, D07 4절·6.2, D12 7.4, CONVENTIONS 3절 (판단 로직은 순수 모듈로 분리)
==============================================================================
"""
