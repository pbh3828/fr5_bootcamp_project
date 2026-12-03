"""
==============================================================================
test_inventory_prompt_report.py
재고 계산(PT-6), 버튼 받기 규칙(PT-7의 판단 부분), 보고서 결과, 설정 읽기의
단위 시험이다. ROS 없이 돌아간다.

[사용] cd src/kitting_task_manager && python3 -m pytest test/test_inventory_prompt_report.py -q
[근거] D10 10절 PT-6, PT-7 / D10 6.2, 7.1, 7.2, 7.4, 8.1, 9.3
[주의] PT-7의 본 시험은 launch_testing 으로 노드에 가짜 버튼 요청을 보내는 것이다(M3).
       여기서는 그 판단을 맡는 prompt.py 만 확인한다.
==============================================================================
"""

import pytest

from kitting_task_manager import prompt
from kitting_task_manager.codes import (
    SOURCE_PICK,
    SOURCE_SCAN,
    EventLevel,
    ReportResult,
    ResultCode,
)
from kitting_task_manager.codes import StockLevel as L
from kitting_task_manager.config import ConfigError, check_config, load_config
from kitting_task_manager.inventory import InventoryTable, level_for
from kitting_task_manager.report import decide_result, stage_for


# ---------------- PT-6 재고 계산 (D10 7.1, 7.2) ----------------
@pytest.mark.parametrize(
    "count, warn_at, critical_at, level",
    [
        (4, 2, 1, L.OK),
        (3, 2, 1, L.OK),
        (2, 2, 1, L.WARN),
        (1, 2, 1, L.CRITICAL),
        (0, 2, 1, L.EMPTY),
        (2, 1, 1, L.OK),  # 2x2, 최대 2개
        (1, 1, 1, L.CRITICAL),  # 2x2는 WARN 단계가 없다
    ],
)
def test_pt6_level_for(count, warn_at, critical_at, level):
    """PT-6: 개수와 기준 조합의 수준이 D10 7.2 표와 같다."""
    assert level_for(count, warn_at, critical_at) == level


def _table(cfg):
    """모든 자리가 UNKNOWN 인 새 재고 표."""
    return InventoryTable(cfg.products)


def test_pt6_starts_unknown_and_scan_fills(cfg):
    """PT-6: 시작할 때 모든 자리가 UNKNOWN이고, 관찰하면 개수와 수준이 채워진다."""
    table = _table(cfg)
    assert len(table.unknown_slots()) == 9
    assert table.last_counts()["1x1_yellow"] is None
    notices = table.observe("S1", count=4, top_height_m=0.025, source=SOURCE_SCAN, now=1.0)
    assert notices == []  # OK 로 바뀔 때는 알림이 없다
    assert (table.record("S1").count, table.record("S1").level) == (4, L.OK)


def test_pt6_count_is_taken_from_vision_not_from_height(cfg):
    """PT-6 (D10 7.1): 개수는 A가 센 값을 그대로 쓴다. 높이는 개수에 영향을 주지 않는다."""
    table = _table(cfg)
    # 펼쳐 둔 블록 3개: 윗면 높이는 한 개 높이(25 mm)지만 개수는 3이다
    table.observe("S1", count=3, top_height_m=0.025, source=SOURCE_SCAN, now=1.0)
    assert (table.record("S1").count, table.record("S1").level) == (3, L.OK)
    assert table.record("S1").top_height_m == pytest.approx(0.025)
    # 겹쳐서 윗면이 높아도 개수는 A의 값이다
    table.observe("S1", count=2, top_height_m=0.050, source=SOURCE_SCAN, now=2.0)
    assert (table.record("S1").count, table.record("S1").level) == (2, L.WARN)


def test_pt6_count_over_capacity_is_cut_with_warning(cfg):
    """PT-6 (D10 7.1): 개수가 최대보다 크면 최대로 자르고 WARN 을 낸다."""
    table = _table(cfg)
    notices = table.observe("S1", count=6, top_height_m=0.025, source=SOURCE_SCAN, now=1.0)
    assert table.record("S1").count == 4
    assert [(n.level, n.popup) for n in notices] == [(EventLevel.WARN, False)]
    assert "최대 4" in notices[0].text


def test_pt6_minus_one_and_popup_once(cfg):
    """PT-6: 집을 때마다 1씩 줄고, 팝업은 위험 단계에 처음 들어설 때만 뜬다 (D10 7.4)."""
    table = _table(cfg)
    table.observe("S1", count=3, top_height_m=0.025, source=SOURCE_PICK, now=1.0)  # 3개, OK
    warn = table.minus_one("S1", count_after=2, top_height_m=0.025, now=2.0)  # 2개 → WARN
    assert [(n.level, n.popup) for n in warn] == [(EventLevel.WARN, False)]
    crit = table.minus_one("S1", count_after=1, top_height_m=0.025, now=3.0)  # 1개 → CRITICAL
    assert [(n.level, n.popup) for n in crit] == [(EventLevel.CRITICAL, True)]
    assert "1/4" in crit[0].text  # 메시지마다 남은 개수 (FR-203)
    empty = table.minus_one("S1", count_after=0, top_height_m=0.0, now=4.0)  # 0개 → EMPTY
    assert [(n.level, n.popup) for n in empty] == [(EventLevel.CRITICAL, False)]
    assert table.record("S1").source == "pick_minus_one"
    assert table.last_counts()["1x1_yellow"] == 0


def test_pt6_tilted_or_wrong_item_is_unknown(cfg):
    """PT-6 (D10 7.1): 기운 블록이 있거나 다른 품목이면 개수를 믿지 않고 UNKNOWN으로 둔다."""
    table = _table(cfg)
    table.observe("S1", count=2, top_height_m=0.025, source=SOURCE_SCAN, now=1.0, tilted=True)
    assert table.record("S1").level == L.UNKNOWN
    table.observe(
        "S2", count=2, top_height_m=0.025, source=SOURCE_SCAN, now=1.0, item_matches=False
    )
    assert table.record("S2").level == L.UNKNOWN


def test_pt6_minus_one_from_unknown_uses_reobserved_count(cfg):
    """PT-6 (D10 7.3): 이전 개수가 UNKNOWN 이면 재관찰 개수를 쓰고 source 는 pick 이다."""
    table = _table(cfg)
    table.minus_one("S1", count_after=3, top_height_m=0.025, now=1.0)
    assert (table.record("S1").count, table.record("S1").source) == (3, "pick")
    # 재관찰에서도 개수를 얻지 못하면(102·201) UNKNOWN 으로 남는다 (제안)
    table.minus_one("S2", count_after=None, top_height_m=0.025, now=1.0)
    assert table.record("S2").level == L.UNKNOWN


# ---------------- PT-7 버튼 받기 규칙 (D10 6.2) ----------------
def _open_halt(book):
    return book.open(
        situation=prompt.SIT_HOLE_HALT,
        code=203,
        case_id="T3",
        text="구멍 4: 이동 중 블록을 놓침",
        order_id="ORD-0007",
        order_prompt_no=2,
    )


def _press(book, **overrides):
    """기본은 '모두 맞는 RETRY'이고, 바꿀 값만 넘겨 check_command 를 부른다."""
    args = {
        "prompt_id": "ORD-0007-P2",
        "command": "RETRY",
        "area_clear_confirmed": True,
        "robot_fault": False,
        "robot_estop": False,
    }
    args.update(overrides)
    return book.check_command(**args)[0]


def test_pt7_prompt_id_and_allowed():
    """PT-7: 창 번호는 주문 번호-P순번이고, 구멍 정지 창에는 버튼 네 개가 있다."""
    spec = _open_halt(prompt.PromptBook())
    assert spec.prompt_id == "ORD-0007-P2"
    assert spec.allowed == ("RETRY", "NEXT", "MANUAL_DONE", "ABORT")
    assert spec.need_area_clear_check


def test_pt7_rejects_bad_commands():
    """PT-7: 오래된 창, 없는 버튼, 로봇 오류 중, 사람 확인 없음은 모두 404."""
    book = prompt.PromptBook()
    _open_halt(book)
    no = ResultCode.NOT_ALLOWED_NOW
    assert _press(book) == ResultCode.OK
    assert _press(book, prompt_id="ORD-0007-P1") == no
    assert _press(book, command="RESTOCK_DONE") == no
    assert _press(book, robot_fault=True) == no
    assert _press(book, robot_estop=True) == no
    assert _press(book, area_clear_confirmed=False) == no


def test_pt7_second_click_is_rejected_after_close():
    """PT-7: 창을 닫은 뒤 온 응답(다른 화면의 늦은 클릭)은 404."""
    book = prompt.PromptBook()
    _open_halt(book)
    closed = book.close()
    assert closed is not None and not closed.active
    assert _press(book) == ResultCode.NOT_ALLOWED_NOW


def test_pt7_soft_estop_prompt_has_reset_only():
    """PT-7: 화면 E-STOP 창은 RESET 하나이고 사람 확인 체크가 필요 없다 (11/19 확정)."""
    book = prompt.PromptBook()
    spec = book.open(situation=prompt.SIT_SOFT_ESTOP, code=210, case_id="X4", text="E-STOP")
    assert spec.prompt_id == "SYS-0001"
    assert spec.allowed == ("RESET",)
    assert not spec.need_area_clear_check
    assert prompt.ALLOWED[prompt.SIT_AFTER_RESET] == ("RETRY", "NEXT", "ABORT")


def test_pt7_restock_prompt_has_restock_done_and_abort():
    """PT-7: 보충 창은 보충 완료와 주문 중단 두 개이고 사람 확인 체크가 필요하다 (11/23 확정)."""
    book = prompt.PromptBook()
    spec = book.open(
        situation=prompt.SIT_RESTOCK,
        code=301,
        case_id="P1",
        text="",
        order_id="ORD-0007",
        order_prompt_no=1,
    )
    assert spec.allowed == ("RESTOCK_DONE", "ABORT")
    assert spec.need_area_clear_check
    assert _press(book, prompt_id="ORD-0007-P1", command="ABORT") == ResultCode.OK
    assert _press(book, prompt_id="ORD-0007-P1", command="RETRY") == ResultCode.NOT_ALLOWED_NOW


@pytest.mark.parametrize(
    "normal_situation, expected",
    [
        (prompt.SIT_HOLE_HALT, ("RETRY", "NEXT", "ABORT")),  # D07 6.5
        (prompt.SIT_INSPECT_FAILED, ("RETRY", "ABORT")),
        (prompt.SIT_PLAN_HALT, ("RETRY", "ABORT")),
        (prompt.SIT_SCAN_HALT, ("RETRY", "ABORT")),
        (prompt.SIT_SELF_CHECK_FAILED, ("RETRY",)),
        (prompt.SIT_ABORT_FAILED, ("ABORT",)),
        (prompt.SIT_FINISH_HALT, ("RETRY",)),
        (prompt.SIT_RESTOCK_HALT, ("RETRY", "ABORT")),  # 보충 대기 중 정지 (제안)
    ],
)
def test_pt7_after_reset_shows_only_buttons_the_stage_can_handle(normal_situation, expected):
    """PT-7 (버그 1·2): 정지 해제 뒤의 버튼 = (그 단계의 일반 버튼) ∩ (RETRY, NEXT, ABORT)."""
    assert prompt.after_reset_allowed(normal_situation) == expected


def test_pt7_open_with_explicit_buttons():
    """PT-7: 창을 열 때 버튼을 따로 주면 그 버튼만 보이고, 문장도 그 버튼만 말한다."""
    book = prompt.PromptBook()
    spec = book.open(
        situation=prompt.SIT_AFTER_RESET,
        code=210,
        case_id="X4",
        text="",
        allowed=("RETRY", "ABORT"),
    )
    assert spec.allowed == ("RETRY", "ABORT")
    text = prompt.build_text(
        situation=prompt.SIT_INSPECT_FAILED, code=210, case_id="X4", allowed=("RETRY", "ABORT")
    )
    # 정지 해제 뒤의 창: 그 창의 버튼 설명만 나오고, [정지 해제] 안내는 나오지 않는다
    assert "[재시도] 한 번 더 고치고 검사" in text.todo
    assert "[확인 후 계속]" not in text.todo and "[정지 해제]" not in text.todo


def test_pt7_abort_failed_prompt_has_abort_only():
    """PT-7: 주문 중단 동작이 실패한 뒤의 창은 주문 중단 하나다."""
    assert prompt.ALLOWED[prompt.SIT_ABORT_FAILED] == ("ABORT",)
    text = prompt.build_text(situation=prompt.SIT_ABORT_FAILED, code=208, case_id="X3")
    assert "[주문 중단]" in text.todo and "[재시도]" not in text.todo


def test_pt7_finish_halt_prompt_has_retry_only():
    """PT-7: 보고서 뒤 HOME 복귀가 실패했을 때의 창은 재시도 하나다 (제안)."""
    assert prompt.ALLOWED[prompt.SIT_FINISH_HALT] == ("RETRY",)
    text = prompt.build_text(
        situation=prompt.SIT_FINISH_HALT, code=208, case_id="X3", step="finish"
    )
    assert "HOME 복귀" in text.where
    assert "[재시도]" in text.todo and "[주문 중단]" not in text.todo


def test_pt7_every_prompt_has_at_most_four_buttons():
    """PT-7: 어느 상황이든 한 창의 버튼은 4개 이하다 (D07 6.5, 11/23 확정)."""
    for situation, allowed in prompt.ALLOWED.items():
        assert len(allowed) <= 4, situation
        assert len(set(allowed)) == len(allowed), situation


# ---------------- 창 문장 세 줄 (D11 6.3) ----------------
def test_prompt_text_has_three_lines_for_hole_halt():
    """창 문장은 1) 구멍·품목·단계·시도 2) 원인과 사례·코드 3) 할 일 세 줄이다."""
    text = prompt.build_text(
        situation=prompt.SIT_HOLE_HALT,
        code=203,
        case_id="T3",
        step="transit_check",
        hole_index=4,
        item_name="야채 참치 1x1 주황",
        attempt=2,
        attempt_limit=3,
    )
    lines = text.window.split("\n")
    # D11 6.3의 보기와 같은 꼴이다
    assert lines == [
        "구멍 4 (야채 참치 1x1 주황) · 이송 중 확인 · 시도 2/3",
        "원인: 블록을 놓쳤고 떨어진 위치를 모릅니다. (T3, 203)",
        "할 일: 떨어진 블록을 찾아 치운 뒤 버튼을 누르세요.",
    ]
    assert text.line == f"{lines[0]} — {lines[1]}"


def test_prompt_text_names_only_buttons_of_that_prompt():
    """셋째 줄은 그 상황의 버튼만 말한다. 버튼이 없는 창은 해제 방법만 말한다."""
    restock = prompt.build_text(
        situation=prompt.SIT_RESTOCK,
        code=301,
        case_id="P1",
        step="observe_slot",
        item_name="저염 햄 1x2 보라",
        slot_id="S7",
    )
    assert "[보충 완료]" in restock.todo and "[주문 중단]" in restock.todo
    assert "[재시도]" not in restock.todo
    assert restock.cause == "원인: 저염 햄 1x2 보라 자리(S7)가 비었습니다. (P1, 301)"

    fault = prompt.build_text(situation=prompt.SIT_ROBOT_FAULT, code=207, case_id="X2")
    assert "[" not in fault.todo and "티칭 펜던트" in fault.todo

    estop = prompt.build_text(situation=prompt.SIT_SOFT_ESTOP, code=210, case_id="X4")
    assert "[정지 해제]" in estop.todo and "[재시도]" not in estop.todo


def test_prompt_text_without_hole_and_with_unknown_code():
    """구멍이 없는 정지는 단계만 적고, 표에 없는 코드도 문장이 만들어진다."""
    text = prompt.build_text(situation=prompt.SIT_SELF_CHECK_FAILED, code=211, step="self_check")
    assert text.where == "자가 점검"
    assert text.cause.endswith("(211)") and "[재시도]" in text.todo
    unknown = prompt.build_text(situation=prompt.SIT_HOLE_HALT, code=999)
    assert unknown.where == "셀" and unknown.cause == "원인: 모르는 결과 코드입니다. (999)"


def test_prompt_text_covers_every_halt_code():
    """정지·보충을 일으킬 수 있는 1xx·2xx·3xx 코드마다 원인 문장이 있다."""
    for code in ResultCode:
        if 100 <= code < 400:
            assert int(code) in prompt.CODE_TEXT, code.name
    for situation in prompt.ALLOWED:
        for command in prompt.ALLOWED[situation]:
            assert command in prompt.BUTTON_LABELS and command in prompt.BUTTON_HINTS


# ---------------- 보고서 결과 (D10 8.1) ----------------
def test_report_result_priority():
    """D10 8.1: ABORTED > FAILED > PARTIAL > COMPLETE 순서로 처음 맞는 것을 고른다."""
    pick = decide_result
    assert pick(aborted=True, failed_after_manual=True, skipped_holes=[1]) == ReportResult.ABORTED
    assert pick(aborted=False, failed_after_manual=True, skipped_holes=[1]) == ReportResult.FAILED
    assert pick(aborted=False, failed_after_manual=False, skipped_holes=[1]) == ReportResult.PARTIAL
    assert pick(aborted=False, failed_after_manual=False, skipped_holes=[]) == ReportResult.COMPLETE


def test_report_stage_mapping():
    """D10 8.1: HoleTree 단계 이름이 AttemptRecord.stage 값으로 바뀐다."""
    assert stage_for("observe_slot") == "detect"
    assert stage_for("reobserve") == "pick"
    assert stage_for("post_insert_check") == "inspect"
    assert stage_for("manual_check") == "inspect"


# ---------------- 설정 읽기 (D10 9.3) ----------------
def test_config_loads_real_files(cfg):
    """D10 9.3: 저장소의 YAML이 읽히고 단위가 SI로 바뀐다."""
    assert len(cfg.products) == 9
    assert set(cfg.boxes) == {"BASIC", "PREMIUM"}
    assert len(cfg.slots) == 9
    assert cfg.task.max_attempts == 3
    assert cfg.task.kit_inspections == 3
    assert cfg.task.recovery_attempts == 1  # 11/23 확정
    assert cfg.task.timeouts.place_s == 90
    assert cfg.products["2x2_red"].stack_height_m == pytest.approx(0.050)
    assert cfg.task.stock_offset_warn_m == pytest.approx(0.005)
    assert cfg.boxes["BASIC"].holes[0].xy_m == pytest.approx((-0.095, 0.0))  # 2x2 쪽부터 (D10 9.2)
    assert cfg.task.reobserve_same_height_tol == pytest.approx(0.5)
    assert cfg.task.reobserve_same_xy_tol_m is None  # 정하기 전 (D10 9.3)


def test_config_missing_dir_fails(tmp_path):
    """D10 9.3: 설정 파일이 없으면 노드를 시작하지 않도록 ConfigError 를 낸다."""
    # tmp_path: pytest 가 주는 빈 임시 폴더
    with pytest.raises(ConfigError):
        load_config(str(tmp_path))


def test_config_rejects_negative_recovery_attempts(cfg):
    """D06 6절: recovery_attempts 는 0 이상이어야 한다 (0이면 07에서 고치지 않는다)."""
    from dataclasses import replace  # 사본을 만들며 일부 값만 바꾼다

    check_config(replace(cfg, task=replace(cfg.task, recovery_attempts=0)))  # 0은 된다
    with pytest.raises(ConfigError, match="recovery_attempts"):
        check_config(replace(cfg, task=replace(cfg.task, recovery_attempts=-1)))


def test_config_requires_recovery_attempts_key(config_dir):
    """D06 6절: task.yaml 에 recovery_attempts 가 없으면 노드를 시작하지 않는다."""
    import yaml

    from kitting_task_manager.config import parse_task

    with open(f"{config_dir}/task.yaml", encoding="utf-8") as f:
        data = yaml.safe_load(f)
    assert parse_task(data).recovery_attempts == 1
    del data["recovery_attempts"]
    with pytest.raises(ConfigError, match="recovery_attempts"):
        parse_task(data)


def test_config_box_structure_reads_measured_values(cfg):
    """D10 9.2: boxes.yaml structure 를 읽는다. 높이와 벽 두께는 실측값이다 (mm → m)."""
    structure = cfg.box_structure
    assert structure.grip_at == "long_wall_center"  # 긴 벽 가운데 (11/24 확정)
    assert set(structure.depth_by_size_m) == {"1x1", "1x2", "2x2"}
    assert set(structure.seated_top_by_size_m) == {"1x1", "1x2", "2x2"}
    # 11/27 BASIC 2x2 구멍에 4 mm 판을 깔아 세 크기의 윗면 높이가 같다
    seated = structure.seated_top_by_size_m
    assert all(v is not None and v > 0.0 for v in seated.values())
    assert seated["2x2"] == pytest.approx(seated["1x1"])  # 2x2 = 1x1
    assert structure.guide_wall_m == pytest.approx(0.011)
    assert structure.wall_thickness_m == pytest.approx(0.003)
    assert [box.n_2x2 for box in (cfg.boxes["BASIC"], cfg.boxes["PREMIUM"])] == [1, 2]


def test_config_box_structure_keeps_null_as_none(config_dir):
    """실측 전 값(null)은 오류가 아니고 None 으로 남는다 (실측 후 기입, D12 6.3)."""
    import yaml

    from kitting_task_manager.config import parse_box_structure

    with open(f"{config_dir}/boxes.yaml", encoding="utf-8") as f:
        data = yaml.safe_load(f)
    data["structure"]["plate_above_floor_mm"] = None
    data["structure"]["seated_top_by_size_mm"] = {"1x1": None, "1x2": None, "2x2": None}
    data["structure"]["grip"]["wall_thickness_mm"] = None
    structure = parse_box_structure(data)
    assert structure.plate_above_floor_m is None and structure.wall_thickness_m is None
    assert set(structure.seated_top_by_size_m.values()) == {None}


def test_config_box_grip_width_is_zero_until_measured(cfg):
    """벽 두께가 null 이면 상자 Goal 의 expected_width_mm 은 0, 재서 넣으면 그 값이다 (제안)."""
    from dataclasses import replace  # 사본을 만들며 일부 값만 바꾼다

    assert cfg.box_structure.grip_width_mm == pytest.approx(3.0)  # 11/26 실측 3 mm
    unmeasured = replace(cfg.box_structure, wall_thickness_m=None)
    assert unmeasured.grip_width_mm == 0.0


def test_config_requires_structure_block(config_dir):
    """D10 9.2: boxes.yaml 에 structure 블록이나 그 키가 없으면 노드를 시작하지 않는다."""
    import yaml

    from kitting_task_manager.config import parse_box_structure

    with open(f"{config_dir}/boxes.yaml", encoding="utf-8") as f:
        data = yaml.safe_load(f)
    assert parse_box_structure(data).plate_above_floor_m is not None
    del data["structure"]["grip"]["wall_thickness_mm"]
    with pytest.raises(ConfigError, match="wall_thickness_mm"):
        parse_box_structure(data)
    del data["structure"]["depth_by_size_mm"]["2x2"]
    with pytest.raises(ConfigError, match="2x2"):
        parse_box_structure(data)
    data["structure"]["depth_by_size_mm"]["2x2"] = 40.5
    data["structure"]["grip"]["wall_thickness_mm"] = 3.0
    # 끼운 높이를 한 값으로 적던 옛 키(seated_top_mm)만 있는 파일은 받지 않는다
    data["structure"]["seated_top_mm"] = data["structure"].pop("seated_top_by_size_mm")
    with pytest.raises(ConfigError, match="seated_top_by_size_mm"):
        parse_box_structure(data)
    del data["structure"]
    with pytest.raises(ConfigError, match="structure"):
        parse_box_structure(data)


def test_config_rejects_n_2x2_that_differs_from_hole_table(cfg):
    """n_2x2 가 구멍 표의 2x2 구멍 수와 다르면 이유를 알려 준다 (A는 이 값으로 상자를 확인한다)."""
    from dataclasses import replace

    boxes = {**cfg.boxes, "BASIC": replace(cfg.boxes["BASIC"], n_2x2=2)}
    with pytest.raises(ConfigError, match="n_2x2"):
        check_config(replace(cfg, boxes=boxes))


def test_config_rejects_bad_reobserve_tolerances(cfg):
    """D10 9.3: 0 < same_height_tol < 1 이고, same_xy_tol_mm 은 null 이거나 0보다 크다."""
    from dataclasses import replace

    for bad in (0.0, 1.0):
        with pytest.raises(ConfigError, match="same_height_tol"):
            check_config(replace(cfg, task=replace(cfg.task, reobserve_same_height_tol=bad)))
    with pytest.raises(ConfigError, match="same_xy_tol_mm"):
        check_config(replace(cfg, task=replace(cfg.task, reobserve_same_xy_tol_m=0.0)))
    # null(정하기 전)과 0보다 큰 값은 된다
    check_config(replace(cfg, task=replace(cfg.task, reobserve_same_xy_tol_m=None)))
    check_config(replace(cfg, task=replace(cfg.task, reobserve_same_xy_tol_m=0.0125)))


def test_config_reads_same_xy_tol_and_requires_the_key(config_dir):
    """D10 9.3: same_xy_tol_mm 은 null 이면 None, 숫자면 m 로 읽고, 키가 없으면 시작하지 않는다."""
    import yaml

    from kitting_task_manager.config import parse_task

    with open(f"{config_dir}/task.yaml", encoding="utf-8") as f:
        data = yaml.safe_load(f)
    assert parse_task(data).reobserve_same_xy_tol_m is None
    data["reobserve"]["same_xy_tol_mm"] = 12.5
    assert parse_task(data).reobserve_same_xy_tol_m == pytest.approx(0.0125)
    del data["reobserve"]["same_xy_tol_mm"]
    with pytest.raises(ConfigError, match="same_xy_tol_mm"):
        parse_task(data)


def test_config_cross_check_catches_bad_slot(cfg):
    """D10 9.3: 품목의 slot_id가 cell.yaml에 없으면 이유를 알려 준다."""
    from dataclasses import replace  # 사본을 만들며 일부 값만 바꾼다

    slots = dict(cfg.slots)
    del slots["S1"]
    with pytest.raises(ConfigError, match="S1"):
        check_config(replace(cfg, slots=slots))


# ---------------- 상자 꺼내기의 설정, 기록, 창 문장 ----------------
def test_config_reads_box_stage_and_jig_as_unmeasured(cfg):
    """D09 9.1: cell.yaml 의 box_stage·box_jig 를 읽는다. 실측 전(null)은 0으로 계산한다."""
    assert set(cfg.box_stage) == {"BASIC", "PREMIUM"}
    assert not cfg.box_jig.measured and not cfg.box_stage["BASIC"].measured
    assert cfg.box_jig.xyz_m == (None, None, None) and cfg.box_jig.yaw_rad is None
    assert cfg.box_jig.xyz_or_zero == (0.0, 0.0, 0.0) and cfg.box_jig.yaw_or_zero == 0.0


def test_config_parses_measured_box_places():
    """box_stage·box_jig 에 값이 있으면 m 와 rad 로 읽는다."""
    import math

    from kitting_task_manager.config import parse_box_places

    stage, jig = parse_box_places(
        {
            "box_stage": {"BASIC": {"xyz_m": [0.2, -0.3, 0.03], "yaw_deg": 90}},
            "box_jig": {"xyz_m": [0.4, 0.0, 0.05], "yaw_deg": 0},
        }
    )
    assert stage["BASIC"].measured and jig.measured
    assert stage["BASIC"].yaw_rad == pytest.approx(math.pi / 2)
    assert jig.xyz_or_zero == (0.4, 0.0, 0.05)
    # 키가 아예 없어도 None 으로 읽는다 (옛 cell.yaml)
    stage, jig = parse_box_places({})
    assert stage == {} and not jig.measured


def test_report_stage_for_box_steps():
    """D10 8.1: box_locate·box_pick·box_place 의 기록 단계는 box_pick 이다."""
    assert [stage_for(s) for s in ("box_locate", "box_pick", "box_place")] == ["box_pick"] * 3


def test_box_halt_prompt_text():
    """상자 꺼내기 정지 창: 재시도·주문 중단 둘이고, 상자 종류와 그리퍼 여는 방법을 적는다."""
    assert prompt.ALLOWED[prompt.SIT_BOX_HALT] == ("RETRY", "ABORT")
    assert prompt.after_reset_allowed(prompt.SIT_BOX_HALT) == ("RETRY", "ABORT")
    text = prompt.build_text(
        situation=prompt.SIT_BOX_HALT, code=204, case_id="K1", step="box_locate", box_type="BASIC"
    )
    assert text.where == "BASIC 상자 · 상자 확인 (상자 대기 자리)"
    assert "BASIC 상자를 찾지 못했거나(K1)" in text.cause and text.cause.endswith("(K1, 204)")
    assert "빈 BASIC 상자를 상자 대기 자리에 바르게 놓고" in text.todo
    assert "상자를 손으로 받친 다음 티칭 펜던트로 그리퍼를 열어" in text.todo
    assert "[재시도]" in text.todo and "건너뛰기" not in text.todo
    # 지그에서 확인이 틀린 T6은 상자를 지그에 바르게 놓으라고 안내한다
    jig = prompt.build_text(
        situation=prompt.SIT_BOX_HALT, code=204, case_id="T6", step="box_place", box_type="BASIC"
    )
    assert jig.cause == "원인: 지그 위 상자가 없거나 어긋났거나 종류가 다릅니다. (T6, 204)"
    assert "상자를 지그에 바르게 놓은 뒤 [재시도]를 누르세요." in jig.todo


# ---------------- 창 문장: D11 6.3 표의 줄마다 ----------------
def _text(situation, code, case_id="", **kwargs):
    return prompt.build_text(situation=situation, code=code, case_id=case_id, **kwargs)


@pytest.mark.parametrize(
    "kwargs, cause, todo",
    [
        (  # P2
            dict(situation=prompt.SIT_HOLE_HALT, code=201, case_id="P2", slot_id="S3"),
            "S3 자리에 다른 품목이 놓여 있습니다.",
            "자리를 바르게 채운 뒤 [재시도]를 누르세요.",
        ),
        (  # 1xx 시도 소진
            dict(situation=prompt.SIT_HOLE_HALT, code=103, case_id="P5", attempt=3),
            "빈손으로 3번 시도했지만 실패했습니다.",
            "블록과 자리를 확인한 뒤 버튼을 고르세요.",
        ),
        (  # 끼운 뒤 빈 구멍
            dict(situation=prompt.SIT_HOLE_HALT, code=203, step="post_insert_check"),
            "끼운 뒤 확인에서 구멍이 비어 있고, 떨어진 블록을 찾지 못했습니다.",
            "구멍과 주변을 확인한 뒤 버튼을 누르세요.",
        ),
        (  # Q5
            dict(situation=prompt.SIT_INSPECT_FAILED, code=205, case_id="Q5"),
            "상자 위에 집을 수 없는 블록이 있습니다.",
            "블록을 치운 뒤 [재시도]를 누르세요.",
        ),
        (  # X1
            dict(situation=prompt.SIT_HOLE_HALT, code=206, case_id="X1"),
            "노드나 장치가 응답하지 않습니다.",
            "노드와 카메라·그리퍼 연결을 확인한 뒤 [재시도]를 누르세요.",
        ),
        (  # X2
            dict(situation=prompt.SIT_HOLE_HALT, code=207, case_id="X2"),
            "로봇이 멈췄습니다(비상정지, 충돌 감지 또는 로봇 오류).",
            "원인을 없애고 티칭 펜던트에서 오류를 해제한 뒤 버튼을 누르세요.",
        ),
        (  # X3
            dict(situation=prompt.SIT_HOLE_HALT, code=208, case_id="X3"),
            "로봇이 목표 자세로 움직이지 못했습니다.",
            "로봇 주변에 걸리는 것이 없는지 확인한 뒤 [재시도]를 누르세요.",
        ),
        (  # 06 검사 3번 불합격
            dict(situation=prompt.SIT_INSPECT_FAILED, code=108, case_id="Q1", inspections=3),
            "품질검사를 3번 했지만 통과하지 못했습니다.",
            "상자를 확인하고 [재시도]나 [확인 후 계속]을 누르세요.",
        ),
        (  # X4
            dict(situation=prompt.SIT_SOFT_ESTOP, code=210, case_id="X4"),
            "화면에서 E-STOP을 눌러 로봇을 멈췄습니다.",
            "로봇 주변을 확인한 뒤 [정지 해제]를 누르세요.",
        ),
    ],
)
def test_prompt_sentences_follow_d11_table(kwargs, cause, todo):
    """원인과 할 일 문장이 D11 6.3 표의 문장이다."""
    text = prompt.build_text(**kwargs)
    assert cause in text.cause and todo in text.todo


def test_retry_count_sentence_only_when_attempts_are_used_up():
    """'N번 시도했지만 실패했습니다'는 시도를 다 썼을 때만 쓴다. 남았으면 코드의 원인 문장이다."""
    used_up = _text(prompt.SIT_HOLE_HALT, 101, "P3", attempt=3, attempt_limit=3)
    assert "블록을 찾지 못함으로 3번 시도했지만 실패했습니다." in used_up.cause
    # 시도가 남았는데 멈춘 경우: 예) 집은 뒤 자리 다시 보기에서 블록을 못 찾음
    early = _text(prompt.SIT_HOLE_HALT, 101, "P3", step="reobserve", attempt=1, attempt_limit=3)
    assert early.cause == "원인: 자리에서 블록을 찾지 못했습니다. (P3, 101)"
    assert "블록과 자리를 확인한 뒤 버튼을 고르세요." in early.todo


def test_prompt_step_labels_follow_d11():
    """단계의 화면 말이 D11 5.2 표와 같다. 새 단계도 이름이 있다."""
    labels = prompt.STEP_LABELS
    assert labels["observe_slot"] == "보관 자리 관찰"
    assert labels["reobserve"] == "자리 다시 보기"
    assert labels["transit_check"] == "이송 중 확인"
    assert labels["post_insert_check"] == "끼운 뒤 확인"
    assert labels["reinsert"] == "떨어진 블록 다시 끼우기"
    assert labels["box_pick"] == "상자 꺼내기" and labels["overview"] == "재고 전체 보기"


# ---------------- 상품 이름 (D10 7.4, 9.1) ----------------
def test_product_display_name_and_labels(cfg):
    """products.yaml 의 display_name 을 읽고, 문장에는 상품 이름과 품목 이름을 함께 쓴다."""
    from dataclasses import replace

    from kitting_task_manager.inventory import stock_name

    orange = cfg.products["1x1_orange"]
    assert (orange.display_name, orange.name) == ("야채 참치", "1x1 주황")
    assert orange.label == "야채 참치 1x1 주황"
    assert stock_name(orange) == "야채 참치 (1x1 주황, S3)"
    # display_name 이 없는 품목은 name 만 쓴다 (제안)
    plain = replace(orange, display_name="")
    assert plain.label == "1x1 주황" and stock_name(plain) == "1x1 주황 (S3)"


def test_stock_warning_text_uses_display_name(cfg):
    """재고 경고 문장: "야채 참치 (1x1 주황, S3) 남은 개수 1/4" (D10 7.4)."""
    table = InventoryTable(cfg.products)
    table.observe("S3", count=2, top_height_m=0.025, source=SOURCE_SCAN, now=1.0)
    notices = table.minus_one("S3", count_after=1, top_height_m=0.025, now=2.0)
    assert notices[0].text == "야채 참치 (1x1 주황, S3) 남은 개수 1/4"
