"""C922 선택 및 화면 비율 보정은 ROS와 분리해 검증한다 (D06, M3 영상만)."""
# node.py에서 ROS 2 통신과 웹캠 실행을 관리하고, capture.py에서는 ROS 2와 관계없는 기능을 따로 분리해서 관리하는 구조야.
# from .capture import fit_frame, resolve_device // node.py에서 여기있는 두 함수 가져다씀

from pathlib import Path

import cv2
import numpy as np

# 웹캠 장치 탐색
# 매개변수 :device장치 지정 방식 또는 경로'auto' ,pattern 장치 검색 패턴	'usb-*C922*video-index0', directory	장치를 검색할 디렉터리	/dev/v4l/by-id
# node.py에서 device, device_pattern 호출함
def resolve_device(device, pattern, directory=Path('/dev/v4l/by-id')):
    if device != 'auto':
        if not Path(device).exists():
            raise FileNotFoundError(f'영상 장치가 없다: {device}')
        return str(device) # 장치 경로반환 -> 장치가 존재한다면 해당경로를 문자열로 반환 -> node.py에서 그 반환값 사용
    #자동 웹캠 검색, 현재 프로젝트에서는 device: auto로 설정되어 있기 때문에 이 코드가 실행
    matches = sorted(directory.glob(pattern))
    #directory.glob은 디렉터리에서 패턴과 일치하는 파일 경로들을 탐색하는 함수야.
    # sort는 검색결과 정렬하고 리스트로 만들어 변환하는 기본 함수

    if not matches:
        raise FileNotFoundError(f'C922를 찾을 수 없다: {directory}/{pattern}')
    if len(matches) > 1:
        raise ValueError('C922가 여러 대다. webcam.yaml의 device에 원하는 by-id 경로를 지정한다.')
    return str(matches[0])

# 웹캠에서 가져온 이미지를 원본 비율을 유지하면서 원하는 출력 해상도로 변환하는 함수야. 뭐 원본보다 크기를 줄여야하니깐 필요하긴하겠네
# 이미지 비율 및 크기 조정 
# 아까 설정한 매개변수도 여기서 사용
def fit_frame(frame, width, height):          # -> 입력값 node.py에서 전달
    # 다른 해상도로 협상돼도 비율을 늘리지 않고 검은 여백으로 맞춘다.
    source_h, source_w = frame.shape[:2]                        # 원본 이미지 해상도 가져오기
    scale = min(width / source_w, height / source_h)
    new_w, new_h = max(1, round(source_w * scale)), max(1, round(source_h * scale))
    resized = cv2.resize(frame, (new_w, new_h), interpolation=cv2.INTER_AREA)
    canvas = np.zeros((height, width, 3), dtype=np.uint8)
    x, y = (width - new_w) // 2, (height - new_h) // 2
    canvas[y:y + new_h, x:x + new_w] = resized
    return canvas # -> 반환값 다시 node.py로 전달 output_width, output_height이쪽으로 반환되어서 받을수도 
