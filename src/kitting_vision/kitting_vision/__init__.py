"""
==============================================================================
kitting_vision
A 파트 비전 노드 패키지다. 손목 카메라(D435) 영상으로 /vision/* 서비스 5개에 답한다.

[모듈] (D08 2.2. 이름과 나눔은 제안이며, 판정 모듈은 PR마다 하나씩 더한다)
  node.py      서비스 처리, 설정 읽기, Hand-Eye 정적 TF 발행        (11-27 빈 틀)
  config.py    vision.yaml·hand_eye.yaml 읽기, 검사, SI 변환       (11-27 빈 틀)
  TODO(A): frame_source.py, geometry.py, color_seg.py, block_analyzer.py,
           marker.py, stock.py, inspector.py
[!] rclpy 는 node.py 와 frame_source.py 에서만 import 한다. 나머지는 로봇·카메라 없이
    pytest 로 시험할 수 있게 순수 Python 으로 둔다 (D08 2.2, CONVENTIONS 3절).
==============================================================================
"""
