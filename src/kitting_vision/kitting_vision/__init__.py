"""
==============================================================================
kitting_vision
A 파트 비전 노드 패키지다. 손목 카메라(D435) 영상으로 /vision/* 서비스 5개에 답한다.

[모듈] (D08 2.2. 이름과 나눔은 제안. 괄호 안은 처음 들어가는 PR)
  node.py         서비스 처리, 설정 읽기, Hand-Eye 정적 TF, debug_image 발행   (빈 틀 → 1 ~ 5단계)
  config.py       설정 다섯 파일 읽기, 검사, SI 변환                         (빈 틀 → 1단계)
  frame_source.py 컬러·깊이·camera_info·TF 를 한 묶음으로                   (1단계, rclpy 씀)
  geometry.py     좌표 변환, 투영, 평면·사각형 맞춤, 높이 지도               (1단계)
  codes.py        결과 코드·상수 (메시지와 같은 숫자, node.py 가 맞춰 봄)     (1단계)
  marker.py       ArUco 마커, check_calibration, locate_box                (2·4단계)
  debug_view.py   판정 결과 그림 (/vision/debug_image)                      (2 ~ 5단계)
  color_segmentation.py HSV 색 나누기                                     (3단계)
  block_analyzer.py 윗면·크기·기울기·틈·겹친 수                            (3단계)
  stock.py        detect_block, estimate_stock                             (3단계)
  inspector.py    inspect_box                                              (5단계)
[!] rclpy 는 node.py 와 frame_source.py 에서만 import 한다. 나머지는 로봇·카메라 없이
    pytest 로 시험할 수 있게 순수 Python 으로 둔다 (D08 2.2, CONVENTIONS 3절).
[이름 풀이] 바깥 패키지가 정한 이름, 짧게 둔 이름과 기호 (한 줄에 하나)
  ArUco: 흑백 칸 무늬로 번호를 나타내는 정사각 인식 마커 (OpenCV aruco 모듈)
  HSV: 색상(Hue, H)·채도(Saturation, S)·명도(Value, V) 로 나눈 색. OpenCV 는 H 0~179, S·V 0~255
  rclpy: ROS 2 의 Python 클라이언트 라이브러리 (ROS Client Library for Python)
  TF: ROS 2 의 좌표 변환(transform) 체계. 좌표계 사이 자세를 /tf, /tf_static 으로 나눈다
==============================================================================
"""
