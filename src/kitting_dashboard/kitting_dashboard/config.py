"""
==============================================================================
config.py
화면에 필요한 설정(products.yaml, boxes.yaml)을 읽어 검사하고 dict 로 돌려준다.

대시보드 서버는 시작할 때 load_ui_config() 를 한 번 부르고, 그 결과를
GET /api/config 로 브라우저에 내려준다. 실행 중에 YAML 을 고쳐도 노드를 다시 켜야
반영된다 (D06 6절).

화면은 그림을 mm 그대로 그리므로 여기서는 단위를 바꾸지 않는다 (키 이름도 _mm 그대로).
노드 사이로 나가는 값이 아니어서 SI 변환 규칙(CONVENTIONS 3절)의 대상이 아니다.

[설정] products.yaml (관리 D): item_code, size, color, name, slot_id, capacity, warn_at,
                                critical_at
       boxes.yaml (관리 D)   : boxes.<키트>.holes[].{hole_index, hole_size, xy_mm, yaw_deg}
       task.yaml (관리 C)    : stock_offset_warn_mm 하나만. 파일이나 키가 없으면 기본값 5
[사용] ui = load_ui_config("/path/to/kitting_bringup/config")
[근거] D11 2.1·4.1·9.2 (GET /api/config), D10 9.1·9.2, D06 6절, NFR-08
[설계서와의 차이] D11 2.1은 products.yaml, boxes.yaml 만 읽는다고 했다. 재고 화면의
    '확인할 것'에 어긋남 경고를 모으려면(D11 7.2) 기준값이 필요해서 task.yaml 의
    stock_offset_warn_mm 을 함께 읽는다. 같은 값을 두 곳에 적지 않기 위해서다 (제안).
==============================================================================
"""

from __future__ import annotations

import os

# dataclass: 필드 선언만으로 __init__ 등을 만들어 주는 데코레이터.
# frozen=True 면 만든 뒤 값을 바꿀 수 없다 (설정은 읽기 전용이어야 하므로).
from dataclasses import dataclass
from typing import Any

import yaml

#: 품목 크기와 구멍 크기에 쓸 수 있는 값 (D07 2절)
SIZES: tuple[str, ...] = ("1x1", "1x2", "2x2")

#: 구멍을 위에서 본 크기 (mm): (상자 x 방향, 상자 y 방향). yaw_deg 가 0일 때다.
#: 1x2 는 긴 쪽을 상자 y축(짧은 변)에 맞춰 둔다 (D12 6.3).
HOLE_SIZE_MM: dict[str, tuple[float, float]] = {
    "1x1": (25.0, 25.0),
    "1x2": (25.0, 50.0),
    "2x2": (50.0, 50.0),
}

#: task.yaml 에 stock_offset_warn_mm 이 없을 때 쓰는 값 (mm). task.yaml 의 기본값과 같다
DEFAULT_STOCK_OFFSET_WARN_MM = 5.0

#: 화면이 쓰는 품목 키 (products.yaml 의 다른 키는 내려주지 않는다)
_PRODUCT_KEYS = (
    "item_code",
    "size",
    "color",
    "name",
    "slot_id",
    "capacity",
    "warn_at",
    "critical_at",
)


class ConfigError(Exception):
    """설정 파일이 없거나 값이 맞지 않을 때 낸다. 노드는 이 예외로 시작을 멈춘다."""


@dataclass(frozen=True)
class UiConfig:
    """화면에 내려줄 설정. to_dict() 가 GET /api/config 의 products, boxes 가 된다."""

    #: 품목 목록. 항목마다 _PRODUCT_KEYS 의 키를 가진 dict
    products: list[dict[str, Any]]
    #: {키트 이름: {"marker_id": 번호, "holes": [{hole_index, hole_size, xy_mm, yaw_deg,
    #:  w_mm, h_mm, choices}]}}. choices 는 그 구멍에 넣을 수 있는 품목 코드 목록 (FR-102)
    boxes: dict[str, dict[str, Any]]
    #: 더미가 자리 중심에서 이만큼 넘게 어긋나면 '확인할 것'에 올린다 (mm, default: 5)
    stock_offset_warn_mm: float

    def product(self, item_code: str) -> dict[str, Any] | None:
        """품목 코드로 품목을 찾는다. 없으면 None."""
        for product in self.products:
            if product["item_code"] == item_code:
                return product
        return None

    def to_dict(self) -> dict[str, Any]:
        """JSON 으로 보낼 dict."""
        return {
            "products": self.products,
            "boxes": self.boxes,
            "stock_offset_warn_mm": self.stock_offset_warn_mm,
        }


# ---------------- 읽기 ----------------
def _read_yaml(config_dir: str, file_name: str, required: bool = True) -> Any:
    """YAML 파일 하나를 읽는다.

    [예외] required 인데 파일이 없거나, 문법이 틀리면 ConfigError
    """
    path = os.path.join(config_dir, file_name)
    if not os.path.isfile(path):
        if required:
            raise ConfigError(f"설정 파일이 없습니다: {path}")
        return None
    try:
        # with: 블록을 나갈 때 파일을 자동으로 닫는다.
        with open(path, encoding="utf-8") as f:
            return yaml.safe_load(f)
    except yaml.YAMLError as e:
        raise ConfigError(f"{file_name} 문법 오류: {e}") from e


def parse_products(raw: Any) -> list[dict[str, Any]]:
    """products.yaml 내용을 검사해 화면용 품목 목록으로 만든다.

    [예외] products 목록이 없거나, 키가 빠졌거나, 크기 값이 틀리거나, 품목 코드가 겹치면
           ConfigError
    """
    items = (raw or {}).get("products") if isinstance(raw, dict) else None
    if not isinstance(items, list) or not items:
        raise ConfigError("products.yaml 에 products 목록이 없습니다")
    products: list[dict[str, Any]] = []
    seen: set[str] = set()
    for index, item in enumerate(items):
        missing = [k for k in _PRODUCT_KEYS if k not in item]
        if missing:
            raise ConfigError(f"products.yaml {index}번째 품목에 키가 없습니다: {missing}")
        if item["size"] not in SIZES:
            raise ConfigError(f"products.yaml {item['item_code']}: size 값이 틀립니다")
        if item["item_code"] in seen:
            raise ConfigError(f"products.yaml: item_code 가 겹칩니다: {item['item_code']}")
        seen.add(item["item_code"])
        products.append({k: item[k] for k in _PRODUCT_KEYS})
    return products


def parse_boxes(raw: Any, products: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """boxes.yaml 내용을 검사해 화면용 상자 표로 만든다.

    [반환] 구멍마다 그림에 쓸 크기(w_mm, h_mm)와 고를 수 있는 품목(choices)을 붙인다.
    [예외] boxes 가 없거나, 구멍 키가 빠졌거나, hole_index 가 0부터 빠짐없이 이어지지
           않거나, 구멍 크기에 맞는 품목이 하나도 없으면 ConfigError
    """
    kits = (raw or {}).get("boxes") if isinstance(raw, dict) else None
    if not isinstance(kits, dict) or not kits:
        raise ConfigError("boxes.yaml 에 boxes 가 없습니다")
    boxes: dict[str, dict[str, Any]] = {}
    for box_type, box in kits.items():
        holes = []
        for hole in (box or {}).get("holes") or []:
            missing = [k for k in ("hole_index", "hole_size", "xy_mm") if k not in hole]
            if missing:
                raise ConfigError(f"boxes.yaml {box_type}: 구멍에 키가 없습니다: {missing}")
            size = hole["hole_size"]
            if size not in SIZES:
                raise ConfigError(f"boxes.yaml {box_type}: hole_size 값이 틀립니다: {size}")
            choices = [p["item_code"] for p in products if p["size"] == size]
            if not choices:
                raise ConfigError(f"boxes.yaml {box_type}: {size} 구멍에 맞는 품목이 없습니다")
            width, height = HOLE_SIZE_MM[size]
            holes.append(
                {
                    "hole_index": int(hole["hole_index"]),
                    "hole_size": size,
                    "xy_mm": [float(hole["xy_mm"][0]), float(hole["xy_mm"][1])],
                    "yaw_deg": float(hole.get("yaw_deg") or 0.0),
                    "w_mm": width,
                    "h_mm": height,
                    "choices": choices,
                }
            )
        holes.sort(key=lambda h: h["hole_index"])  # lambda: 정렬 기준을 주는 이름 없는 함수
        if [h["hole_index"] for h in holes] != list(range(len(holes))) or not holes:
            raise ConfigError(f"boxes.yaml {box_type}: hole_index 는 0부터 빠짐없이 매깁니다")
        boxes[str(box_type)] = {"marker_id": (box or {}).get("marker_id"), "holes": holes}
    return boxes


def load_ui_config(config_dir: str) -> UiConfig:
    """설정 폴더에서 화면용 설정을 읽는다.

    [호출] kitting_dashboard 가 시작할 때 한 번
    [인자] config_dir: kitting_bringup/config 폴더 경로
    [예외] ConfigError (파일 없음, 문법 오류, 값 오류)
    """
    products = parse_products(_read_yaml(config_dir, "products.yaml"))
    boxes = parse_boxes(_read_yaml(config_dir, "boxes.yaml"), products)
    task = _read_yaml(config_dir, "task.yaml", required=False) or {}
    offset = task.get("stock_offset_warn_mm") if isinstance(task, dict) else None
    return UiConfig(
        products=products,
        boxes=boxes,
        stock_offset_warn_mm=(
            float(offset) if offset is not None else DEFAULT_STOCK_OFFSET_WARN_MM
        ),
    )
