"""
==============================================================================
fake_webcam.py
고정 웹캠 노드(kitting_webcam, W)를 대신하는 가짜 노드다. mode:=fake 에서 뜬다.

[하는 일]
  - 이송 중간 검사 지점에서 '든 블록이 주문과 같은가'를 가짜 세계 값으로 답한다.
  - 오류 주입 T4가 걸리면 106 HELD_BLOCK_MISMATCH를 돌려준다.
[연결] 제공 (W → C, 진짜 노드와 같은 이름과 타입. D07 6.2)
  srv /webcam/check_held_block   kitting_interfaces/srv/CheckHeldBlock
  topic /fake/world_event        가짜 노드끼리 세계를 맞춤 (node_base.py)
[설정] 파라미터 config_dir, scenario_file, inject_case, inject_at_attempt (node_base.py)
[사용] ros2 run kitting_fake fake_webcam
[근거] D06 9.1, D07 6.2, D06 4.2 (검사 지점 ② 이송 중간)
[설계서와의 차이] /webcam/image_raw 영상은 내지 않는다.
                  TODO(C, D): 화면 시험에 영상이 필요하면 단색 영상을 발행한다.
[주의] task.yaml의 use_webcam이 false면 C는 이 서비스를 부르지 않는다 (D07 6.2).
[!] 진짜 kitting_webcam과 함께 띄우지 않는다 (같은 서비스 이름, D06 9.3).
==============================================================================
"""

from __future__ import annotations

import rclpy

from kitting_fake.injector import EFFECT_MISMATCH, TARGET_CHECK_HELD_BLOCK
from kitting_fake.node_base import FakeNodeBase
from kitting_fake.scenario import other_item
from kitting_interfaces.msg import ResultCode
from kitting_interfaces.srv import CheckHeldBlock


class FakeWebcam(FakeNodeBase):
    """CheckHeldBlock을 가짜 세계 값으로 답하는 노드."""

    def __init__(self) -> None:
        super().__init__("fake_webcam")
        # ---------------- 서비스 서버 (D07 6.2) ----------------
        self.create_service(CheckHeldBlock, "/webcam/check_held_block", self._on_check_held_block)

    def _on_check_held_block(
        self, request: CheckHeldBlock.Request, response: CheckHeldBlock.Response
    ) -> CheckHeldBlock.Response:
        """든 블록의 색·크기가 expected_item과 같은지 답한다.

        [호출] C가 이송 중간(transit_check)에서 구멍마다 한 번 (use_webcam이 true일 때)
        [반환] code: OK / 103 EMPTY_GRASP (손에 블록이 안 보임)
               / 106 HELD_BLOCK_MISMATCH (다른 블록, 주입 T4 포함)
        """
        injection = self.injector.check(TARGET_CHECK_HELD_BLOCK)
        with self.world_lock:
            held = self.world.held_item

        if injection is not None:
            self.get_logger().warn(
                f"든 블록 확인: 오류 주입 {injection.case_id} ({injection.code})"
            )
            response.code = injection.code
            response.block_visible = True
            if injection.effect == EFFECT_MISMATCH:
                response.detected_item = other_item(self.cfg, request.expected_item, True)
            response.confidence = 1.0
            return response

        # 1) 손에 블록이 없으면 103. C는 이것을 T3(203)로 바꿔 정지한다 (D10 5.2).
        if not held:
            response.code = ResultCode.EMPTY_GRASP
            response.block_visible = False
            return response
        response.block_visible = True
        response.detected_item = held
        response.confidence = 1.0
        # 2) 다른 블록이면 106 (T4), 같으면 OK
        if held != request.expected_item:
            response.code = ResultCode.HELD_BLOCK_MISMATCH
        else:
            response.code = ResultCode.OK
        return response


def main(args: list[str] | None = None) -> None:
    """노드를 만들고 종료할 때까지 돈다. [호출] ros2 run / launch"""
    rclpy.init(args=args)
    node = FakeWebcam()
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
