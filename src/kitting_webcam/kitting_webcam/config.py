"""
==============================================================================
config.py
webcam.yaml 을 읽어 검사하고, 판정 모듈(held_block.py)이 쓰는 객체로 돌려준다.

노드는 시작할 때 load_config() 를 한 번 부른다. 실행 중에 YAML 을 고쳐도 노드를 다시
켜야 반영된다 (D06 6절).

실측 전 값(null)은 None 으로 둔다. 영상 발행은 null 이 있어도 되고, 이송 중 확인
(CheckHeldBlock)만 '판정할 수 없음'이 된다 (CheckConfig.ready).

[설정] webcam.yaml (관리 W, D 담당): camera, held_block_check, colors
       products.yaml (관리 D)      : item_code, size, color 만. 인식한 색과 크기를 품목
                                      코드로 바꾸는 데 쓴다. 없으면 색·크기만으로 만든다
[사용] cfg = load_config("/path/to/kitting_bringup/config")
[근거] D06 6절, D12 7.4, D07 2절 (품목 코드 <크기>_<색>), CONVENTIONS 3절, NFR-08
[설계서와의 차이] D06 6절은 W가 읽는 파일을 webcam.yaml 하나로 적었다. 품목 9종의
    크기·색 조합을 두 파일에 적지 않으려고 products.yaml 도 읽는다 (없어도 동작, 제안).
==============================================================================
"""

from __future__ import annotations

import os

# dataclass: 필드 선언만으로 __init__ 등을 만들어 주는 데코레이터.
# frozen=True 면 만든 뒤 값을 바꿀 수 없다 (설정은 읽기 전용이어야 하므로).
from dataclasses import dataclass, field
from typing import Any, Mapping

import yaml

from kitting_webcam.held_block import CheckConfig, ColorRange, Roi

#: 품목 크기에 쓸 수 있는 값 (D07 2절)
SIZES: tuple[str, ...] = ("1x1", "1x2", "2x2")


class ConfigError(Exception):
    """설정 파일이 없거나 값이 맞지 않을 때 낸다. 노드는 이 예외로 시작을 멈춘다."""


@dataclass(frozen=True)
class CameraConfig:
    """촬영 설정 (webcam.yaml 의 camera)."""

    #: 장치. int 면 /dev/video<숫자>, str 이면 장치 경로 (default: 0)
    device: int | str = 0
    #: 받는 영상 크기 (픽셀, default: 640 × 360)
    width_px: int = 640
    height_px: int = 360
    #: 초당 장 수이자 발행 주기 (Hz). 범위 1 ~ 30 (default: 10)
    fps: float = 10.0
    #: 카메라에서 받는 압축 형식 네 글자 (default: "MJPG")
    fourcc: str = "MJPG"
    #: 발행하는 영상의 header.frame_id (default: "webcam")
    frame_id: str = "webcam"
    #: 자동 초점·노출·화이트밸런스를 켤지 (default: 모두 False, D12 7.4)
    autofocus: bool = False
    auto_exposure: bool = False
    auto_white_balance: bool = False
    #: 고정 초점·노출·색온도. None 이면 건드리지 않는다 (실측 전)
    focus: float | None = None
    exposure: float | None = None
    white_balance_k: float | None = None
    #: 영상이 이 시간 넘게 오지 않으면 장치를 다시 연다 (s, default: 2.0)
    reopen_after_s: float = 2.0


@dataclass(frozen=True)
class WebcamConfig:
    """webcam.yaml 전체."""

    camera: CameraConfig
    #: 이송 중 확인의 기준 (held_block.py 가 쓴다)
    check: CheckConfig
    #: 품목 표 {item_code: (size, color)}. products.yaml 이 없으면 빈 사전
    items: dict[str, tuple[str, str]] = field(default_factory=dict)
    #: 색 범위를 실물에서 맞춘 날짜와 사람. 아직이면 ""
    colors_measured_on: str = ""


# ---------------- 읽기 도우미 ----------------
def _read_yaml(path: str, required: bool = True) -> Any:
    """YAML 파일 하나를 읽는다.

    [예외] required 인데 파일이 없거나, 문법이 틀리면 ConfigError
    """
    if not os.path.isfile(path):
        if required:
            raise ConfigError(f"설정 파일이 없습니다: {path}")
        return None
    try:
        # with: 블록을 나갈 때 파일을 자동으로 닫는다.
        with open(path, encoding="utf-8") as f:
            return yaml.safe_load(f)
    except yaml.YAMLError as e:
        raise ConfigError(f"{os.path.basename(path)} 문법 오류: {e}") from e


def _number(value: Any, key: str, low: float, high: float) -> float:
    """숫자인지, 범위 안인지 확인한다.

    [예외] 숫자가 아니거나 범위를 벗어나면 ConfigError (어느 키인지 적는다)
    """
    # bool 은 int 의 한 종류라 true/false 가 숫자로 통과하지 않게 따로 막는다.
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ConfigError(f"webcam.yaml {key}: 숫자가 아닙니다 ({value!r})")
    if not low <= value <= high:
        raise ConfigError(f"webcam.yaml {key}: 범위 {low} ~ {high} 를 벗어났습니다 ({value})")
    return float(value)


def _optional(value: Any, key: str, low: float, high: float) -> float | None:
    """null 이면 None, 아니면 _number 와 같다 (실측 전 값을 받기 위한 것)."""
    return None if value is None else _number(value, key, low, high)


# ---------------- 구역별 해석 ----------------
def parse_camera(raw: Mapping[str, Any] | None) -> CameraConfig:
    """webcam.yaml 의 camera 를 읽는다. 빠진 키는 기본값을 쓴다."""
    raw = raw or {}
    default = CameraConfig()
    device = raw.get("device", default.device)
    if isinstance(device, bool) or not isinstance(device, (int, str)):
        raise ConfigError(f"webcam.yaml camera.device: 숫자나 경로가 아닙니다 ({device!r})")
    fourcc = str(raw.get("fourcc", default.fourcc))
    if len(fourcc) != 4:
        raise ConfigError(f"webcam.yaml camera.fourcc: 네 글자가 아닙니다 ({fourcc!r})")
    return CameraConfig(
        device=device,
        width_px=int(_number(raw.get("width_px", default.width_px), "camera.width_px", 160, 1920)),
        height_px=int(
            _number(raw.get("height_px", default.height_px), "camera.height_px", 90, 1080)
        ),
        fps=_number(raw.get("fps", default.fps), "camera.fps", 1, 30),
        fourcc=fourcc,
        frame_id=str(raw.get("frame_id", default.frame_id)),
        autofocus=bool(raw.get("autofocus", False)),
        auto_exposure=bool(raw.get("auto_exposure", False)),
        auto_white_balance=bool(raw.get("auto_white_balance", False)),
        focus=_optional(raw.get("focus"), "camera.focus", 0, 255),
        exposure=_optional(raw.get("exposure"), "camera.exposure", 1, 10000),
        white_balance_k=_optional(
            raw.get("white_balance_k"), "camera.white_balance_k", 2000, 10000
        ),
        reopen_after_s=_number(
            raw.get("reopen_after_s", default.reopen_after_s), "camera.reopen_after_s", 1, 30
        ),
    )


def parse_colors(raw: Mapping[str, Any] | None) -> tuple[dict[str, ColorRange], str]:
    """webcam.yaml 의 colors 를 읽는다.

    [반환] ({색 이름: ColorRange}, measured_on)
    [예외] 색이 하나도 없거나, h 구간이 [아래, 위] 꼴이 아니거나, 값이 범위 밖이면 ConfigError
    """
    raw = raw or {}
    colors: dict[str, ColorRange] = {}
    for name, spec in raw.items():
        if name == "measured_on":
            continue
        if not isinstance(spec, Mapping) or not isinstance(spec.get("h"), list) or not spec["h"]:
            raise ConfigError(f"webcam.yaml colors.{name}: h 구간이 없습니다")
        ranges = []
        for pair in spec["h"]:
            if not isinstance(pair, (list, tuple)) or len(pair) != 2:
                raise ConfigError(f"webcam.yaml colors.{name}.h: [아래, 위] 꼴이 아닙니다")
            low = int(_number(pair[0], f"colors.{name}.h", 0, 179))
            high = int(_number(pair[1], f"colors.{name}.h", 0, 179))
            if low > high:
                raise ConfigError(f"webcam.yaml colors.{name}.h: 아래 값이 위 값보다 큽니다")
            ranges.append((low, high))
        colors[str(name)] = ColorRange(
            h_ranges=tuple(ranges),
            s_min=int(_number(spec.get("s_min", 0), f"colors.{name}.s_min", 0, 255)),
            v_min=int(_number(spec.get("v_min", 0), f"colors.{name}.v_min", 0, 255)),
        )
    if not colors:
        raise ConfigError("webcam.yaml colors: 색 범위가 하나도 없습니다")
    return colors, str(raw.get("measured_on") or "")


def parse_check(raw: Mapping[str, Any] | None, colors: dict[str, ColorRange]) -> CheckConfig:
    """webcam.yaml 의 held_block_check 를 읽는다. null 은 None 으로 둔다 (실측 전)."""
    raw = raw or {}
    roi_raw = raw.get("roi_px") or {}
    roi_values = [roi_raw.get(k) for k in ("x", "y", "width", "height")]
    roi: Roi | None = None
    if all(v is not None for v in roi_values):
        # zip(..., strict=True): 두 목록을 짝지어 돈다. 길이가 다르면 오류로 알려 준다.
        x, y, width, height = (
            int(_number(v, f"held_block_check.roi_px.{k}", 0, 4000))
            for k, v in zip(("x", "y", "width", "height"), roi_values, strict=True)
        )
        if width < 1 or height < 1:
            raise ConfigError("webcam.yaml held_block_check.roi_px: 크기가 0 입니다")
        roi = Roi(x, y, width, height)
    elif any(v is not None for v in roi_values):
        raise ConfigError(
            "webcam.yaml held_block_check.roi_px: x, y, width, height 를 모두 적습니다"
        )

    sizes_raw = raw.get("size_area_px") or {}
    unknown = set(sizes_raw) - set(SIZES)
    if unknown:
        raise ConfigError(
            f"webcam.yaml held_block_check.size_area_px: 모르는 크기 {sorted(unknown)}"
        )
    size_area = {
        size: _number(area, f"held_block_check.size_area_px.{size}", 1, 4_000_000)
        for size, area in sizes_raw.items()
        if area is not None
    }
    return CheckConfig(
        roi=roi,
        colors=colors,
        min_block_area_px=_optional(
            raw.get("min_block_area_px"), "held_block_check.min_block_area_px", 1, 4_000_000
        ),
        dominant_ratio_min=_number(
            raw.get("dominant_ratio_min", 0.6), "held_block_check.dominant_ratio_min", 0.5, 1.0
        ),
        size_area_px=size_area,
        size_tolerance=_number(
            raw.get("size_tolerance", 0.3), "held_block_check.size_tolerance", 0.1, 0.5
        ),
        frame_max_age_s=_number(
            raw.get("frame_max_age_s", 1.0), "held_block_check.frame_max_age_s", 0.2, 5.0
        ),
    )


def parse_items(raw: Any) -> dict[str, tuple[str, str]]:
    """products.yaml 에서 품목 표 {item_code: (size, color)} 를 만든다. 없으면 빈 사전."""
    products = raw.get("products") if isinstance(raw, Mapping) else None
    items: dict[str, tuple[str, str]] = {}
    for product in products or []:
        if isinstance(product, Mapping) and {"item_code", "size", "color"} <= set(product):
            items[str(product["item_code"])] = (str(product["size"]), str(product["color"]))
    return items


def load_config(config_dir: str) -> WebcamConfig:
    """설정 폴더에서 webcam.yaml (과 있으면 products.yaml)을 읽는다.

    [호출] kitting_webcam 이 시작할 때 한 번
    [인자] config_dir: kitting_bringup/config 폴더 경로
    [예외] ConfigError (파일 없음, 문법 오류, 값 오류)
    """
    raw = _read_yaml(os.path.join(config_dir, "webcam.yaml"))
    if not isinstance(raw, Mapping):
        raise ConfigError("webcam.yaml 에 내용이 없습니다")
    colors, measured_on = parse_colors(raw.get("colors"))
    products = _read_yaml(os.path.join(config_dir, "products.yaml"), required=False)
    return WebcamConfig(
        camera=parse_camera(raw.get("camera")),
        check=parse_check(raw.get("held_block_check"), colors),
        items=parse_items(products),
        colors_measured_on=measured_on,
    )
