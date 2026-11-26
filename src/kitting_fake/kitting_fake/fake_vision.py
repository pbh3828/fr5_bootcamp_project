"""
==============================================================================
fake_vision.py
A 파트 비전 노드(kitting_vision)를 대신하는 가짜 노드다. mode:=fake 에서 뜬다.

[하는 일]
  - 카메라 없이, 가짜 세계(World)의 값으로 비전 서비스 5종에 답한다.
  - 오류 주입(inject_case)이 걸리면 그 호출에서 정해진 결과 코드를 돌려준다.
[연결] 제공 (모두 A → C, 진짜 노드와 같은 이름과 타입. D07 6.1)
  srv /vision/check_calibration  kitting_interfaces/srv/CheckCalibration
  srv /vision/detect_block       kitting_interfaces/srv/DetectBlock
  srv /vision/estimate_stock     kitting_interfaces/srv/EstimateStock
  srv /vision/locate_box         kitting_interfaces/srv/LocateBox
  srv /vision/inspect_box        kitting_interfaces/srv/InspectBox
  topic /fake/world_event        가짜 노드끼리 세계를 맞춤 (node_base.py)
[설정] 파라미터 config_dir, scenario_file, inject_case, inject_at_attempt (node_base.py)
[사용] ros2 run kitting_fake fake_vision
       (보통은 ros2 launch kitting_bringup kitting.launch.py mode:=fake)
[근거] D06 9.1, D07 6.1, D08 5절 (진짜 노드의 판정 순서)
[설계서와의 차이]
  - /vision/debug_image와 Hand-Eye 정적 TF는 내지 않는다 (C가 쓰지 않음).
  - Pose의 방향(orientation)은 단위 쿼터니언으로 둔다. 가짜 모션이 쓰지 않기 때문이다.
  - InspectBox 의 extra_block_poses 는 가짜 세계의 '상자 위 블록'을 가짜 위치로 낸다
    (scenario.box_block_xyz). fake_motion 은 그 위치로 어느 블록인지 되찾는다 (제안).
  - LocateBox 가 상자 대기 자리를 보는지 지그를 보는지는 로봇이 마지막으로 도착한 자세
    (가짜 세계의 view)로 정한다. 진짜 A도 요청에 '어디를 보는지'가 없어 같은 방법을 쓴다 (제안).
  - 자리 안 블록의 위치는 가짜 배치(scenario.slot_block_xyz)로 낸다 (제안).
[!] 진짜 kitting_vision과 함께 띄우지 않는다 (같은 서비스 이름, D06 9.3).
==============================================================================
"""

from __future__ import annotations

import math

import rclpy
from geometry_msgs.msg import Pose

from kitting_fake.injector import (
    EFFECT_BOX_TYPE_MISMATCH,
    EFFECT_EXTRA_BLOCK,
    EFFECT_EXTRA_BLOCK_LYING,
    EFFECT_HOLE_DROP_GRASPABLE,
    EFFECT_HOLE_DROP_LYING,
    EFFECT_HOLE_EMPTY,
    EFFECT_HOLE_NOT_SEATED,
    EFFECT_HOLE_WRONG_COLOR,
    EFFECT_HOLE_WRONG_SIZE,
    EFFECT_MISMATCH,
    TARGET_CHECK_CALIBRATION,
    TARGET_DETECT_BLOCK,
    TARGET_INSPECT_BOX_FULL,
    TARGET_INSPECT_BOX_SINGLE,
    TARGET_LOCATE_BOX,
    TARGET_LOCATE_STAGE,
)
from kitting_fake.node_base import FakeNodeBase
from kitting_fake.scenario import (
    BOX_AT_STAGE,
    OP_DROP_FROM_HOLE,
    OP_PUT_ON_BOX,
    OP_SET_HOLE,
    WorldError,
    box_block_xyz,
    other_item,
    slot_block_xyz,
)
from kitting_interfaces.msg import HoleInspection, HoleTarget, ResultCode, SlotStock
from kitting_interfaces.srv import (
    CheckCalibration,
    DetectBlock,
    EstimateStock,
    InspectBox,
    LocateBox,
)

#: 상자 대기 자리를 보는 관찰 자세 이름 (D07 7절 GoPose). 이 자세에서 부른 LocateBox 는
#: 상자 대기 자리의 상자를 찾는다
VIEW_BOX_STAGE = "BOX_STAGE_VIEW"
#: 전체 자리를 한 화면에 보는 관찰 자세 이름 (D07 7절 GoPose)
VIEW_ALL = "SHELF_VIEW_ALL"
#: CheckCalibration이 돌려주는 가짜 오차. 합격 기준은 3 mm, 2도 (D08 5.1)
FAKE_POSITION_ERROR_MM = 0.5
FAKE_ANGLE_ERROR_DEG = 0.2
#: 보정 점검 실패(주입 CAL)일 때 돌려주는 Hand-Eye 오차 (mm, deg). 가짜 값
FAKE_BAD_POSITION_ERROR_MM = 9.9
FAKE_BAD_ANGLE_ERROR_DEG = 3.0
#: 덜 끼운 블록이 제자리보다 더 솟은 높이 (m). 가짜 값
NOT_SEATED_EXTRA_M = 0.005


class FakeVision(FakeNodeBase):
    """비전 서비스 5종을 가짜 세계 값으로 답하는 노드."""

    def __init__(self) -> None:
        super().__init__("fake_vision")
        # ---------------- 서비스 서버 (D07 6.1) ----------------
        self.create_service(
            CheckCalibration, "/vision/check_calibration", self._on_check_calibration
        )
        self.create_service(DetectBlock, "/vision/detect_block", self._on_detect_block)
        self.create_service(EstimateStock, "/vision/estimate_stock", self._on_estimate_stock)
        self.create_service(LocateBox, "/vision/locate_box", self._on_locate_box)
        self.create_service(InspectBox, "/vision/inspect_box", self._on_inspect_box)

    # ---------------- 00 자가 점검 ----------------

    def _on_check_calibration(
        self, request: CheckCalibration.Request, response: CheckCalibration.Response
    ) -> CheckCalibration.Response:
        """Hand-Eye 오차 확인. 주입이 없으면 합격 값을 돌려준다.

        [호출] C가 00 자가 점검에서 한 번 (D06 4.1 phase 0). 점검 실패 뒤 RETRY 때 다시
        [반환] code: OK / 211 CALIBRATION_ERROR (주입 CAL, SC-08). 실패면 오차도 크게 낸다
        """
        injection = self.injector.check(TARGET_CHECK_CALIBRATION)
        if injection is not None:
            self.get_logger().warn(f"보정 점검: 오류 주입 {injection.case_id} ({injection.code})")
            response.code = injection.code
            response.position_error_mm = FAKE_BAD_POSITION_ERROR_MM
            response.angle_error_deg = FAKE_BAD_ANGLE_ERROR_DEG
            return response
        response.code = ResultCode.OK
        response.position_error_mm = FAKE_POSITION_ERROR_MM
        response.angle_error_deg = FAKE_ANGLE_ERROR_DEG
        return response

    # ---------------- 05 자리 관찰 ----------------

    def _on_detect_block(
        self, request: DetectBlock.Request, response: DetectBlock.Response
    ) -> DetectBlock.Response:
        """자리 위에서 다시 보고 집을 블록 하나를 고른다. 판정 순서는 D08 5.2를 따른다.

        [호출] C가 자리 관찰(observe_slot)과 집은 뒤 재관찰(reobserve)에서 (D06 4.2)
        [반환] code: OK / 101 / 102 / 201 / 301, 주입 때는 그 코드
        """
        det = response.detection
        det.slot_id = request.slot_id
        det.expected_item = request.expected_item
        injection = self.injector.check(TARGET_DETECT_BLOCK)

        with self.world_lock:
            slot = self.world.slots.get(request.slot_id)
            spec = self.cfg.slots.get(request.slot_id)
            if slot is None or spec is None:
                self.get_logger().warn(f"자리 {request.slot_id}: 설정에 없는 자리 (101)")
                response.code = ResultCode.BLOCK_NOT_FOUND
                return response
            expected = request.expected_item or slot.item_code

            if injection is not None:
                # 오류 주입: 세계는 그대로 두고 응답만 바꾼다.
                response.code = injection.code
                if injection.effect == EFFECT_MISMATCH:
                    det.found = True
                    det.matches = False
                    det.detected_item = other_item(self.cfg, expected, same_size=True)
                self.get_logger().warn(
                    f"자리 {request.slot_id}: 오류 주입 {injection.case_id} ({injection.code})"
                )
                return response

            # 1) 자리가 비었으면 보충 대기 (P1, 301)
            if slot.count == 0:
                response.code = ResultCode.OUT_OF_STOCK
                return response
            det.found = True
            det.detected_item = slot.top_item
            det.matches = slot.top_item == expected
            # 2) 다른 품목이 놓여 있으면 즉시 정지 (P2, 201)
            if not det.matches:
                response.code = ResultCode.SLOT_STOCK_MISMATCH
                return response
            # 3) 기울었으면 재시도 (P4, 102)
            if slot.tilted:
                response.code = ResultCode.BLOCK_NOT_GRASPABLE
                return response
            # 4) 정상: 이때만 top_pose, grasp_yaw, top_height, count_estimate 를 채운다 (D08 5.2).
            #    고른 블록은 가장 높은 것, 같으면 바깥쪽이다 (D08 4.2, SlotState.chosen)
            product = self.cfg.products[slot.item_code]
            cell, level = slot.chosen
            x, y, z = slot_block_xyz(
                (spec.x_m, spec.y_m),
                spec.floor_z_m,
                spec.yaw_rad,
                product.size,
                product.stack_height_m,
                slot.capacity,
                cell,
                level,
            )
            det.top_pose = _pose(x, y, z)
            det.top_height = float(z)
            det.grasp_yaw = float(spec.yaw_rad)
            det.count_estimate = slot.count  # 자리 안 블록 수: 펼쳐 둔 것 + 겹친 것
            det.graspable = True
            det.confidence = 1.0
            response.code = ResultCode.OK
            return response

    # ---------------- SC-03 재고파악 ----------------

    def _on_estimate_stock(
        self, request: EstimateStock.Request, response: EstimateStock.Response
    ) -> EstimateStock.Response:
        """관찰 자세 하나에서 자리별 재고를 잰 결과를 돌려준다.

        [호출] C가 재고파악(ScanTree)에서 전체 한 번, UNKNOWN 자리마다 한 번, 그리고 주문마다
               05 처음의 전체 보기에서 한 번 (D10 3.3)
        [주의] A는 개수와 LEVEL_EMPTY·LEVEL_UNKNOWN만 정한다. 경고 단계는 C가 계산한다
               (D08 4.4). 그래서 여기서도 LEVEL_OK, LEVEL_EMPTY, LEVEL_UNKNOWN만 쓴다.
        """
        full_view = request.view_name == VIEW_ALL
        now = self.get_clock().now().to_msg()
        with self.world_lock:
            # 비우면 그 자세의 모든 자리. S1~S9는 글자 순서가 곧 번호 순서다.
            slot_ids = list(request.slot_ids) or sorted(self.world.slots)
            for slot_id in slot_ids:
                slot = self.world.slots.get(slot_id)
                spec = self.cfg.slots.get(slot_id)
                if slot is None or spec is None:
                    self.get_logger().warn(f"자리 {slot_id}: 설정에 없는 자리, 건너뜀")
                    continue
                product = self.cfg.products[slot.item_code]
                stock = SlotStock()
                stock.slot_id = slot_id
                stock.item_code = slot.item_code
                stock.capacity = slot.capacity
                stock.measured_at = now
                stock.source = "scan"
                if full_view and slot.hidden_in_full_view:
                    # 전체 관찰에서 가려진 자리. C가 SLOT_VIEW로 다시 본다 (D10 7.5).
                    stock.level = SlotStock.LEVEL_UNKNOWN
                    stock.item_matches = True
                else:
                    stock.count = slot.count
                    # 가장 높은 블록 윗면: 겹친 곳이 있으면 두 층, 없으면 한 층 (D07 5.1)
                    top = spec.floor_z_m + slot.top_level * product.stack_height_m
                    stock.top_height = float(top)
                    stock.level = SlotStock.LEVEL_EMPTY if slot.count == 0 else SlotStock.LEVEL_OK
                    stock.item_matches = slot.count == 0 or slot.top_item == slot.item_code
                    stock.detected_item = "" if stock.item_matches else slot.top_item
                    stock.tilted = slot.tilted
                response.slots.append(stock)
        # TODO(C): 자리 밖 블록(stray_blocks)과 offset_mm은 시나리오에 값을 두면 여기서 채운다.
        response.code = ResultCode.OK
        return response

    # ---------------- 04 상자 확인 ----------------

    def _on_locate_box(
        self, request: LocateBox.Request, response: LocateBox.Response
    ) -> LocateBox.Response:
        """상자 종류와 위치를 돌려준다. 지그 위 상자면 구멍별 위치와 점유도 돌려준다.

        [호출] C가 05 처음의 상자 꺼내기에서 두 번: GoPose(BOX_STAGE_VIEW) 뒤 상자 대기 자리의
               상자를 찾을 때, 지그에 놓은 뒤 GoPose(BOX_VIEW) 에서 확인할 때 (D07 6.1)
        [반환] 상자 대기 자리: OK(box_pose 만, holes 는 비움) / 204 (K1 box_type 비움, K2 채움)
               지그: OK / 204 BOX_PROBLEM (상자 없음, 종류 다름, 주입 T6)
        """
        with self.world_lock:
            at_stage = self.world.view == VIEW_BOX_STAGE
        if at_stage:
            return self._locate_stage_box(request, response)

        injection = self.injector.check(TARGET_LOCATE_BOX)
        if injection is not None:
            self.get_logger().warn(f"상자 확인: 오류 주입 {injection.case_id} ({injection.code})")
            response.code = injection.code
            return response

        with self.world_lock:
            if not self.world.box_present:
                response.code = ResultCode.BOX_PROBLEM
                return response
            response.box_type = self.world.box_type
            if request.expected_box_type and request.expected_box_type != self.world.box_type:
                response.code = ResultCode.BOX_PROBLEM
                return response

            box = self.cfg.boxes[self.world.box_type]
            origin_x, origin_y, origin_z = self.scenario.box_origin_xyz_m
            yaw = self.scenario.box_yaw_rad
            response.box_pose = _pose(origin_x, origin_y, origin_z, yaw)
            cos_yaw, sin_yaw = math.cos(yaw), math.sin(yaw)
            for hole in box.holes:
                target = HoleTarget()
                target.hole_index = hole.hole_index
                target.hole_size = hole.hole_size
                # 상자 좌표(상자 안 마커 원점)의 구멍 위치를 base_link로 돌려 옮긴다.
                x = origin_x + cos_yaw * hole.x_m - sin_yaw * hole.y_m
                y = origin_y + sin_yaw * hole.x_m + cos_yaw * hole.y_m
                target.pose = _pose(x, y, origin_z)
                target.yaw = float(yaw + hole.yaw_rad)
                # 이미 블록이 든 구멍 (T6). 정지할지는 C가 판단한다 (D10 4.2).
                target.occupied = bool(self.world.holes[hole.hole_index].item_code)
                response.holes.append(target)
        response.code = ResultCode.OK
        return response

    def _locate_stage_box(
        self, request: LocateBox.Request, response: LocateBox.Response
    ) -> LocateBox.Response:
        """상자 대기 자리에서 주문한 종류의 상자를 찾는다 (D07 6.1, D08 5.4).

        [반환] OK: box_type 과 box_pose 를 채우고 holes 는 비운다
               204: 상자가 없으면 box_type 을 비우고(K1), 다른 종류면 읽은 종류를 채운다(K2)
        """
        injection = self.injector.check(TARGET_LOCATE_STAGE)
        with self.world_lock:
            box_at, box_type = self.world.box_at, self.world.box_type
        if injection is not None:
            self.get_logger().warn(
                f"상자 대기 자리: 오류 주입 {injection.case_id} ({injection.code})"
            )
            response.code = injection.code
            if injection.effect == EFFECT_BOX_TYPE_MISMATCH:
                # K2: 주문과 다른 종류를 읽었다
                others = [name for name in self.cfg.boxes if name != request.expected_box_type]
                response.box_type = others[0] if others else box_type
            return response
        if box_at != BOX_AT_STAGE:
            response.code = ResultCode.BOX_PROBLEM  # K1: 대기 자리에 상자가 없다
            return response
        response.box_type = box_type
        if request.expected_box_type and request.expected_box_type != box_type:
            response.code = ResultCode.BOX_PROBLEM  # K2: 다른 종류가 놓여 있다
            return response
        x, y, z, yaw = self.cfg.box_stage.get(box_type, (0.0, 0.0, 0.0, 0.0))
        response.box_pose = _pose(x, y, z, yaw)
        response.code = ResultCode.OK
        return response

    # ---------------- 05 끼운 직후 확인, 06 품질검사 ----------------

    def _on_inspect_box(
        self, request: InspectBox.Request, response: InspectBox.Response
    ) -> InspectBox.Response:
        """구멍마다 검사 결과(verdict)를 돌려준다. 판정 순서는 D08 5.5를 따른다.

        [호출] C가 끼운 직후 확인(구멍 하나)과 06 품질검사(전체)에서 (D06 4.2, 4.3)
        [반환] code: OK / 204 BOX_PROBLEM. 구멍별 결과는 holes.
               상자 위에 떨어져 있는 블록은 extra_block_poses 와 extra_block_graspable 로 낸다
        [순서] 1) 주입이 걸렸으면 세계를 먼저 바꾼다 (구멍을 망가뜨리거나 블록을 상자 위에 둠)
               2) 구멍마다 세계를 보고 verdict 를 정한다
               3) 상자 위 블록을 자리 번호 순서로 응답에 싣는다
        """
        skipped = set(request.skipped_holes)
        to_check = [item for item in request.expected if item.hole_index not in skipped]
        # 구멍 하나면 끼운 직후 확인(I1), 여럿이면 06 품질검사(Q1~Q6)로 본다.
        single = len(request.expected) == 1
        injection = self.injector.check(
            TARGET_INSPECT_BOX_SINGLE if single else TARGET_INSPECT_BOX_FULL
        )
        if injection is not None and injection.code != 0:
            self.get_logger().warn(f"검사: 오류 주입 {injection.case_id} ({injection.code})")
            response.code = injection.code
            return response

        if not self.world.box_present:
            response.code = ResultCode.BOX_PROBLEM
            return response

        if injection is not None:
            self.get_logger().warn(f"검사: 오류 주입 {injection.case_id} ({injection.effect})")
            if injection.effect in (EFFECT_EXTRA_BLOCK, EFFECT_EXTRA_BLOCK_LYING):
                # Q5: 포장 위에 남는 블록 하나를 둔다. 품목은 아무것이나 (설정의 첫 품목).
                self._change(
                    OP_PUT_ON_BOX,
                    item_code=next(iter(self.cfg.products)),
                    graspable=injection.effect == EFFECT_EXTRA_BLOCK,
                )
            elif injection.effect in (EFFECT_HOLE_DROP_GRASPABLE, EFFECT_HOLE_DROP_LYING):
                # 끼운 블록이 빠져 상자 위에 떨어져 있다. 구멍은 빈다 (FR-310).
                if to_check:
                    self._change(
                        OP_DROP_FROM_HOLE,
                        hole_index=to_check[0].hole_index,
                        graspable=injection.effect == EFFECT_HOLE_DROP_GRASPABLE,
                    )
            elif to_check:
                self._spoil_hole(injection.effect, to_check[0].hole_index, to_check[0].item_code)

        origin_z = self.scenario.box_origin_xyz_m[2]
        box = self.cfg.boxes[self.world.box_type]
        with self.world_lock:
            for item in request.expected:
                result = HoleInspection()
                result.hole_index = item.hole_index
                result.expected_item = item.item_code
                hole = self.world.holes.get(item.hole_index)
                spec = box.hole(item.hole_index)
                if item.hole_index in skipped:
                    result.verdict = HoleInspection.VERDICT_SKIPPED
                elif hole is None or spec is None or not hole.item_code:
                    result.verdict = HoleInspection.VERDICT_EMPTY  # Q4
                else:
                    result.detected_item = hole.item_code
                    extra = 0.0 if hole.seated else NOT_SEATED_EXTRA_M
                    result.top_height = float(origin_z + spec.seated_top_m + extra)
                    if self._size_of(hole.item_code) != hole.hole_size:
                        result.verdict = HoleInspection.VERDICT_WRONG_SIZE  # Q2
                    elif not hole.seated:
                        result.verdict = HoleInspection.VERDICT_NOT_SEATED  # I1, Q3
                    elif hole.item_code != item.item_code:
                        result.verdict = HoleInspection.VERDICT_WRONG_COLOR  # Q1
                    else:
                        result.verdict = HoleInspection.VERDICT_OK
                response.holes.append(result)
            # 상자 위에 떨어져 있는 블록 (구멍 밖). 위치는 자리 번호로 정한 가짜 값이다.
            # sorted(..., key=...): 자리 번호가 작은 것부터 싣는다
            for block in sorted(self.world.on_box, key=lambda b: b.spot):
                x, y, z = box_block_xyz(self.scenario.box_origin_xyz_m, block.spot)
                response.extra_block_poses.append(_pose(x, y, z))
                response.extra_block_graspable.append(block.graspable)
        response.code = ResultCode.OK
        return response

    def _change(self, op: str, **kwargs: object) -> None:
        """세계를 바꾸되, 할 수 없는 동작이면 오류 로그만 남긴다 (검사 오류 주입용).

        [인자] op: scenario.OP_*, kwargs: 그 동작의 인자
        """
        # **kwargs: 이름 붙은 인자를 몇 개든 받아 그대로 넘기는 문법
        try:
            self.change_world(op, **kwargs)
        except WorldError as exc:
            self.get_logger().error(f"검사 주입 실패 ({op}): {exc}")

    def _spoil_hole(self, effect: str, hole_index: int, expected_item: str) -> None:
        """검사 오류 주입: 구멍 하나를 불량 상태로 바꾸고 다른 가짜 노드에 알린다.

        [호출] _on_inspect_box가 주입할 때 한 번
        [인자] effect: injector.EFFECT_HOLE_*, hole_index: 바꿀 구멍,
               expected_item: 그 구멍에 있어야 할 품목
        """
        with self.world_lock:
            hole = self.world.holes.get(hole_index)
            current = hole.item_code if hole is not None else ""
        if effect == EFFECT_HOLE_NOT_SEATED:
            item, seated = current or expected_item, False
        elif effect == EFFECT_HOLE_WRONG_COLOR:
            item, seated = other_item(self.cfg, expected_item, same_size=True), True
        elif effect == EFFECT_HOLE_WRONG_SIZE:
            item, seated = other_item(self.cfg, expected_item, same_size=False), True
        elif effect == EFFECT_HOLE_EMPTY:
            item, seated = "", True
        else:
            self.get_logger().error(f"모르는 검사 주입 효과: {effect}")
            return
        try:
            self.change_world(OP_SET_HOLE, hole_index=hole_index, item_code=item, seated=seated)
        except WorldError as exc:
            self.get_logger().error(f"구멍 {hole_index} 주입 실패: {exc}")

    def _size_of(self, item_code: str) -> str:
        """품목 코드의 크기("1x1" 등)를 돌려준다. 모르는 품목이면 코드 앞부분을 쓴다."""
        product = self.cfg.products.get(item_code)
        return product.size if product else item_code.split("_")[0]


def _pose(x: float, y: float, z: float, yaw: float = 0.0) -> Pose:
    """base_link 기준 Pose를 만든다. 방향은 z축 회전(yaw, rad)만 넣는다."""
    pose = Pose()
    pose.position.x = float(x)
    pose.position.y = float(y)
    pose.position.z = float(z)
    pose.orientation.z = math.sin(yaw / 2.0)
    pose.orientation.w = math.cos(yaw / 2.0)
    return pose


def main(args: list[str] | None = None) -> None:
    """노드를 만들고 종료할 때까지 돈다. [호출] ros2 run / launch"""
    rclpy.init(args=args)
    node = FakeVision()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


if __name__ == "__main__":
    main()
