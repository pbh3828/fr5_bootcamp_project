"""장치 선택과 다른 영상 비율 입력에서의 보정 결과를 확인한다."""
from pathlib import Path
import numpy as np
import pytest
from kitting_webcam.capture import fit_frame, resolve_device


def test_choose_c922_only_and_reject_ambiguous(tmp_path):
    (tmp_path/'usb-Other-video-index0').touch()
    with pytest.raises(FileNotFoundError):
        resolve_device('auto', 'usb-*C922*video-index0', tmp_path)
    camera = tmp_path/'usb-Logitech_C922_A-video-index0'
    camera.touch()
    (tmp_path/'usb-Logitech_C922_A-video-index1').touch()
    assert resolve_device('auto', 'usb-*C922*video-index0', tmp_path) == str(camera)
    (tmp_path/'usb-Logitech_C922_B-video-index0').touch()
    with pytest.raises(ValueError):
        resolve_device('auto', 'usb-*C922*video-index0', tmp_path)


def test_resize_keeps_aspect_without_stretch():
    frame = np.full((480,640,3),255,dtype=np.uint8)
    output = fit_frame(frame,640,360)
    assert output.shape == (360,640,3)
    assert np.all(output[:, :80] == 0)
    assert np.all(output[:, 80:560] == 255)
    assert np.all(output[:, 560:] == 0)
