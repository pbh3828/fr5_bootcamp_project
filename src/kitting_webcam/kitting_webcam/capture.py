"""C922 선택 및 화면 비율 보정은 ROS와 분리해 검증한다 (D06, M3 영상만)."""
from pathlib import Path

import cv2
import numpy as np


def resolve_device(device, pattern, directory=Path('/dev/v4l/by-id')):
    if device != 'auto':
        if not Path(device).exists():
            raise FileNotFoundError(f'영상 장치가 없다: {device}')
        return str(device)
    matches = sorted(directory.glob(pattern))
    if not matches:
        raise FileNotFoundError(f'C922를 찾을 수 없다: {directory}/{pattern}')
    if len(matches) > 1:
        raise ValueError('C922가 여러 대다. webcam.yaml의 device에 원하는 by-id 경로를 지정한다.')
    return str(matches[0])


def fit_frame(frame, width, height):
    # 다른 해상도로 협상돼도 비율을 늘리지 않고 검은 여백으로 맞춘다.
    source_h, source_w = frame.shape[:2]
    scale = min(width / source_w, height / source_h)
    new_w, new_h = max(1, round(source_w * scale)), max(1, round(source_h * scale))
    resized = cv2.resize(frame, (new_w, new_h), interpolation=cv2.INTER_AREA)
    canvas = np.zeros((height, width, 3), dtype=np.uint8)
    x, y = (width - new_w) // 2, (height - new_h) // 2
    canvas[y:y + new_h, x:x + new_w] = resized
    return canvas
