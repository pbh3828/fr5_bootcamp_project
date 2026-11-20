"""
==============================================================================
test_report_files.py
보고서 파일(JSON, CSV)과 영상 저장 규칙의 시험이다 (DT-2, DT-3). ROS 없이 돌아간다.

[사용] cd src/kitting_dashboard && python3 -m pytest test/test_report_files.py -q
[근거] D10 8.4 (보고서 형식, 영상 저장 시점), D06 7.1 (저장 위치), D11 8.4,
       D10 10절 DT-2·DT-3
[주의] DT-3의 본 시험은 가짜 영상 토픽으로 실제 파일이 생기는지 보는 것이다 (M4).
       여기서는 '언제, 어떤 이름으로' 저장하는지만 확인한다.
==============================================================================
"""

import csv
import io
import json

import pytest

from kitting_dashboard import report_files as rf


# ---------------- DT-2 보고서 파일 ----------------
def test_dt2_json_matches_spec_example(report) -> None:
    """DT-2: JSON 은 D10 8.4 예시와 같은 키이고 시각은 한국 시간이다."""
    data = rf.build_report_json(report)
    assert list(data) == [
        "order_id",
        "box_type",
        "result",
        "started_at",
        "finished_at",
        "items",
        "skipped_holes",
        "manual_holes",
        "summary",
        "attempts",
    ]
    assert data["result"] == "PARTIAL"
    assert data["started_at"] == "2026-11-25 14:02:11"  # UTC 05:02:11 → 한국 시간
    assert data["finished_at"] == "2026-11-25 14:09:47"
    assert data["summary"] == {"attempts": 14, "auto_recovered": 2, "halts": 2, "duration_s": 456}
    assert data["attempts"][1] == {
        "stamp": "2026-11-25 14:03:05",
        "hole_index": 1,
        "item_code": "1x2_purple",
        "attempt": 1,
        "stage": "pick",
        "code": 103,
        "case_id": "P5",
        "operator_action": "",
    }


def test_auto_recovered_needs_done_without_button(report) -> None:
    """auto_recovered: 1xx 뒤 관리자 버튼 없이 끝낸 구멍만 센다 (D10 8.4, NFR-06)."""
    assert rf.count_auto_recovered(report) == 2  # 구멍 1, 5. 구멍 2는 RETRY 버튼이 있었다
    report["skipped_holes"] = [4, 5]  # 구멍 5를 건너뛴 것으로 바꾸면 끝낸 것이 아니다
    assert rf.count_auto_recovered(report) == 1


def test_dt2_csv_columns_and_kst(report) -> None:
    """DT-2: CSV 는 시도 한 번이 한 줄이고 열 이름이 D10 8.4와 같다."""
    rows = list(csv.reader(io.StringIO(rf.build_report_csv(report))))
    assert rows[0] == [
        "time_kst",
        "hole_index",
        "item_code",
        "attempt",
        "stage",
        "code",
        "case_id",
        "operator_action",
    ]
    assert len(rows) == 1 + 14
    assert rows[2] == ["2026-11-25 14:03:05", "1", "1x2_purple", "1", "pick", "103", "P5", ""]


def test_dt2_files_are_written_under_kst_date_folder(tmp_path, report) -> None:
    """DT-2: reports/<한국 날짜>/<주문 번호>.json 과 .csv 가 생긴다 (D06 7.1)."""
    # 한국 시간으로는 11/26 이지만 UTC 로는 11/25 인 주문 → 폴더는 한국 날짜다
    report["started_at"] = "2026-11-25T15:30:00.000000Z"
    report["finished_at"] = "2026-11-25T15:37:36.000000Z"
    json_path, csv_path = rf.write_report_files(tmp_path, report)
    assert json_path == tmp_path / "reports" / "2026-11-26" / "ORD-0007.json"
    assert csv_path == tmp_path / "reports" / "2026-11-26" / "ORD-0007.csv"
    saved = json.loads(json_path.read_text(encoding="utf-8"))
    assert saved["started_at"] == "2026-11-26 00:30:00"
    assert csv_path.read_bytes().startswith(b"\xef\xbb\xbf")  # 엑셀용 UTF-8 BOM
    # 내려받기: 날짜 폴더를 몰라도 주문 번호로 찾는다 (D11 8.4)
    assert rf.find_report_file(tmp_path, "ORD-0007", "json") == json_path
    assert rf.find_report_file(tmp_path, "ORD-0007", "csv") == csv_path
    assert rf.find_report_file(tmp_path, "ORD-9999", "json") is None


# pytest.mark.parametrize: 같은 시험을 값만 바꿔 여러 번 돌린다.
@pytest.mark.parametrize("name", ["../secret", "a/b", "", ".hidden", "ORD 1", "..", "x\\y"])
def test_unsafe_names_are_refused(tmp_path, name) -> None:
    """URL 로 받은 이름에 경로 글자가 있으면 파일을 찾지 않는다 (기록 폴더 밖을 못 읽게)."""
    assert rf.is_safe_name(name) is False
    assert rf.find_report_file(tmp_path, name, "json") is None
    assert rf.find_image_file(tmp_path, name, "h0_inspect_1.jpg") is None
    assert rf.list_images(tmp_path, name) == []


def test_export_csv_merges_attempts_and_events_by_time() -> None:
    """D11 8.4: 기간 내보내기는 시도와 이벤트를 시간 순서로 한 파일에 담는다."""
    attempts = [
        {
            "stamp": "2026-11-25T05:03:05.000000Z",
            "order_id": "ORD-0007",
            "hole_index": 1,
            "item_code": "1x2_purple",
            "attempt": 1,
            "stage": "pick",
            "code": 103,
            "case_id": "P5",
            "operator_action": "",
        }
    ]
    events = [
        {
            "stamp": "2026-11-25T05:06:00.000000Z",
            "order_id": "ORD-0007",
            "level": "HALT",
            "code": 203,
            "case_id": "T3",
            "text": "구멍 4: 이동 중 블록을 놓침(T3)",
        },
        {
            "stamp": "2026-11-25T05:02:15.000000Z",
            "order_id": "ORD-0007",
            "level": "INFO",
            "code": 0,
            "case_id": "",
            "text": "순서: 구멍 0, 1, 2",
        },
    ]
    rows = list(csv.DictReader(io.StringIO(rf.build_export_csv(attempts, events))))
    assert [r["kind"] for r in rows] == ["event", "attempt", "event"]
    assert rows[1]["time_kst"] == "2026-11-25 14:03:05" and rows[1]["stage"] == "pick"
    assert rows[2]["level"] == "HALT" and rows[2]["text"].endswith("(T3)")


# ---------------- DT-3 영상 저장 ----------------
@pytest.mark.parametrize(
    "level, step, expected",
    [
        (0, "post_insert_check", True),  # 끼운 직후 확인의 INFO 이벤트
        (0, "inspect", True),  # 06 품질검사의 INFO 이벤트
        (0, "pick", False),  # 그 밖의 INFO 는 저장하지 않는다
        (1, "pick", True),  # WARN 이상은 단계와 상관없이 저장
        (2, "", True),
        (3, "transit_check", True),
    ],
)
def test_dt3_when_to_save_image(level, step, expected) -> None:
    """DT-3: 검사 단계의 INFO 이벤트와 WARN 이상 이벤트에서만 영상을 저장한다 (D10 8.4)."""
    assert rf.should_save_image({"level": level}, {"step": step}) is expected


def test_dt3_no_state_yet() -> None:
    """/task/state 를 아직 못 받았으면 INFO 는 저장하지 않고 WARN 은 저장한다."""
    assert rf.should_save_image({"level": 0}, None) is False
    assert rf.should_save_image({"level": 1}, None) is True


def test_dt3_image_name_and_unique_path(tmp_path) -> None:
    """DT-3: 이름은 h<구멍>_<단계>_<시도>.jpg 이고, 시점마다 파일 하나가 되게 겹치지 않는다."""
    assert rf.image_file_name(2, "inspect", 1) == "h2_inspect_1.jpg"  # D06 7.1 의 예
    assert rf.image_file_name(-1, "", 0) == "hx_event_0.jpg"
    state = {"order_id": "ORD-0001", "current_hole": 2, "step": "inspect", "attempt": 1}
    event = {"order_id": "ORD-0001", "level": 0}
    first = rf.image_path(tmp_path, event, state)
    assert first == tmp_path / "images" / "ORD-0001" / "h2_inspect_1.jpg"
    first.parent.mkdir(parents=True)
    first.write_bytes(b"jpg")
    second = rf.image_path(tmp_path, event, state)
    assert second.name == "h2_inspect_1_2.jpg"  # 같은 시도에서 한 번 더 저장할 때
    second.write_bytes(b"jpg")
    assert rf.list_images(tmp_path, "ORD-0001") == ["h2_inspect_1.jpg", "h2_inspect_1_2.jpg"]
    assert rf.find_image_file(tmp_path, "ORD-0001", "h2_inspect_1.jpg") == first
    assert rf.find_image_file(tmp_path, "ORD-0001", "none.jpg") is None


def test_dt3_event_without_order_goes_to_no_order_folder(tmp_path) -> None:
    """주문과 무관한 이벤트(재고 경고 등)의 영상은 NO_ORDER 폴더에 둔다 (제안)."""
    path = rf.image_path(tmp_path, {"order_id": "", "level": 1}, None)
    assert path == tmp_path / "images" / "NO_ORDER" / "hx_event_0.jpg"
