"""
==============================================================================
test_config_webfiles.py
설정 읽기(config.py)와 화면 파일 찾기(webfiles.py)의 시험이다. ROS 없이 돌아간다.

저장소의 실제 products.yaml, boxes.yaml 을 읽으므로, YAML 을 잘못 고치면 이 시험이 먼저
알려 준다. 화면 파일(HTML, JS)이 빠지지 않았는지도 함께 본다.

[사용] cd src/kitting_dashboard && python3 -m pytest test/test_config_webfiles.py -q
[근거] D11 4.1·9.2 (GET /api/config), D10 9.1·9.2, D12 6.3, D11 2.3 (정적 화면 파일)
==============================================================================
"""

import re
from pathlib import Path

import pytest

from kitting_dashboard import config, webfiles
from kitting_dashboard.config import ConfigError

#: 패키지 안의 화면 파일 폴더
STATIC_DIR = Path(webfiles.__file__).resolve().parent / "static"


# ---------------- 설정 ----------------
def test_real_config_has_9_products_and_2_kits(ui) -> None:
    """실제 설정: 품목 9종, 키트 2종, 키트마다 구멍 9개 (11/19 확정)."""
    assert len(ui.products) == 9
    assert set(ui.boxes) == {"BASIC", "PREMIUM"}
    for box in ui.boxes.values():
        assert [h["hole_index"] for h in box["holes"]] == list(range(9))
    sizes = [h["hole_size"] for h in ui.boxes["BASIC"]["holes"]]
    assert (sizes.count("1x1"), sizes.count("1x2"), sizes.count("2x2")) == (6, 2, 1)


def test_hole_drawing_size(ui) -> None:
    """상자 그림용 크기: 1x2 는 긴 쪽이 상자 y축이다 (D12 6.3)."""
    by_size = {h["hole_size"]: h for h in ui.boxes["PREMIUM"]["holes"]}
    assert (by_size["1x1"]["w_mm"], by_size["1x1"]["h_mm"]) == (25.0, 25.0)
    assert (by_size["1x2"]["w_mm"], by_size["1x2"]["h_mm"]) == (25.0, 50.0)
    assert (by_size["2x2"]["w_mm"], by_size["2x2"]["h_mm"]) == (50.0, 50.0)


def test_config_dict_is_what_screen_needs(ui) -> None:
    """GET /api/config 의 products 는 화면이 쓰는 키만 가진다 (높이·폭 같은 값은 빼고)."""
    data = ui.to_dict()
    assert set(data) == {"products", "boxes", "stock_offset_warn_mm"}
    assert set(data["products"][0]) == {
        "item_code",
        "size",
        "color",
        "name",
        "slot_id",
        "capacity",
        "warn_at",
        "critical_at",
    }
    assert ui.product("1x2_purple")["slot_id"] == "S7" and ui.product("none") is None
    assert data["stock_offset_warn_mm"] > 0


def test_missing_or_broken_config_stops_node(tmp_path) -> None:
    """설정 파일이 없거나 값이 틀리면 ConfigError 로 시작을 멈춘다."""
    with pytest.raises(ConfigError):
        config.load_ui_config(str(tmp_path))  # 파일 없음
    with pytest.raises(ConfigError):
        config.parse_products({"products": [{"item_code": "1x1_red"}]})  # 키 빠짐
    products = config.parse_products(
        {
            "products": [
                {
                    "item_code": "1x1_yellow",
                    "size": "1x1",
                    "color": "yellow",
                    "name": "1x1 노랑",
                    "slot_id": "S1",
                    "capacity": 4,
                    "warn_at": 2,
                    "critical_at": 1,
                }
            ]
        }
    )
    hole = {"hole_index": 0, "hole_size": "2x2", "xy_mm": [0, 0]}
    with pytest.raises(ConfigError):
        config.parse_boxes({"boxes": {"A": {"holes": [hole]}}}, products)  # 맞는 품목 없음
    gap = {"hole_index": 1, "hole_size": "1x1", "xy_mm": [0, 0]}
    with pytest.raises(ConfigError):
        config.parse_boxes({"boxes": {"A": {"holes": [gap]}}}, products)  # 0번이 빠짐


def test_task_yaml_is_optional(tmp_path, config_dir) -> None:
    """task.yaml 이 없으면 어긋남 기준은 기본값 5 mm 다."""
    for name in ("products.yaml", "boxes.yaml"):
        (tmp_path / name).write_bytes((Path(config_dir) / name).read_bytes())
    ui = config.load_ui_config(str(tmp_path))
    assert ui.stock_offset_warn_mm == config.DEFAULT_STOCK_OFFSET_WARN_MM


# ---------------- 화면 파일 ----------------
def test_static_dir_is_found_from_source_tree() -> None:
    """빌드하지 않아도 패키지 안의 static 폴더를 찾는다."""
    assert webfiles.find_static_dir("") == STATIC_DIR
    assert webfiles.find_static_dir(str(STATIC_DIR)) == STATIC_DIR
    # 틀린 web_dir 을 줘도 패키지 안의 폴더로 물러난다
    assert webfiles.find_static_dir("/no/such/folder") == STATIC_DIR


def test_index_references_existing_files() -> None:
    """index.html 이 부르는 CSS, JS 파일이 모두 있고, 바깥 주소(CDN)를 쓰지 않는다."""
    html = (STATIC_DIR / "index.html").read_text(encoding="utf-8")
    # <script src=...> 와 <link href=...> 만 본다 (내려받기용 <a href> 는 화면 파일이 아니다)
    links = re.findall(r'<(?:script|link)\b[^>]*?(?:src|href)="([^"]+)"', html)
    assert links, "index.html 에 CSS·JS 가 없습니다"
    for link in links:
        assert not link.startswith(("http://", "https://", "//")), link  # CDN 금지 (D11 2.3)
        assert link.startswith("/static/"), link
        assert webfiles.resolve_static(STATIC_DIR, link[len("/static/") :]) is not None, link


@pytest.mark.parametrize(
    "relative", ["../node.py", "..\\node.py", "js/../../node.py", "/etc/passwd", "none.js", "js"]
)
def test_paths_outside_static_are_refused(relative) -> None:
    """화면 폴더 밖을 가리키거나 없는 파일은 내려주지 않는다."""
    assert webfiles.resolve_static(STATIC_DIR, relative) is None


def test_media_types() -> None:
    """확장자에 맞는 Content-Type 을 준다."""
    assert webfiles.media_type(Path("a.js")).startswith("application/javascript")
    assert webfiles.media_type(Path("a.html")).startswith("text/html")
    assert webfiles.media_type(Path("a.JPG")) == "image/jpeg"
    assert webfiles.media_type(Path("a.bin")) == "application/octet-stream"
