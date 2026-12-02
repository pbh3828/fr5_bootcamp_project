"""고정 자세 Pick·Place 실행 명령. 로봇은 움직이지 않고 motion_node 에 액션 요청만 보낸다.

[사용] cmd 서버와 motion_node 를 먼저 켠다.
    ros2 run kitting_motion pick_place --slot S1 --hole 8     # S1 에서 집어 hole_index 8(T7) 에 놓기
    ros2 run kitting_motion pick_place --slot S1              # 집기만
    ros2 run kitting_motion pick_place --hole T7              # 놓기만 (블록을 든 상태)
    ros2 run kitting_motion pick_place --box PREMIUM --jig    # 대기 자리 상자를 꺼내 지그에 놓기
    (12-02)
    ros2 run kitting_motion pick_place --box PREMIUM          # 상자 꺼내기만
    ros2 run kitting_motion pick_place --jig                  # 지그에 놓기만 (상자를 든 상태)

  --slot  S1~S9 또는 1~9
  --hole  hole_index 0~8 (D07, boxes.yaml, 0부터) 또는 팀원 측정표의 T1~T9
          T 번호와 hole_index 는 순서가 다르다 (TEAM_T_TO_HOLE, cell.yaml HOLE_ABOVE 줄 끝 # T 주석)
  --item  품목 코드 (생략하면 products.yaml 에서 slot 의 품목을 찾는다. 로그용)
  --box   상자 종류 BASIC | PREMIUM: Pick(SOURCE_BOX), cell.yaml BOX_ABOVE_<종류>·BOX_PICK_<종류>
  (12-02 추가)
  --jig   Place(TARGET_JIG), cell.yaml JIG_ABOVE·JIG_PLACE (12-02 추가). --slot·--hole 과 같이 쓰지
  않는다

Pick 결과가 0 이 아니면(빈손 103, 이상 104 등) Place 를 보내지 않는다.
Ctrl+C 를 누르면 진행 중인 요청을 취소한다 (motion_node 가 정지 명령을 보낸다).
움직임과 안전 검사는 모두 motion_node 가 한다 (D06 10.1: 로봇 명령은 kitting_motion 한 곳에서만).
"""
import argparse
import sys
from pathlib import Path
from typing import Dict, Optional, Tuple

PICK_ACTION = "/motion/pick"
#: 팀원 측정표 T 번호 → hole_index (boxes.yaml). 12-02 문강호 이름 맞바꿈과 같은 짝이다
#: (cell.yaml HOLE_ABOVE_* / HOLE_PLACE_* 줄 끝 # T 주석). 같은 줄 안에서 좌우가 반대다.
TEAM_T_TO_HOLE = {1: 1, 2: 0, 3: 3, 4: 2, 5: 5, 6: 4, 7: 8, 8: 7, 9: 6}
PLACE_ACTION = "/motion/place"


def parse_slot(text: str) -> str:
    """'S1', 's1', '1' → 'S1'."""
    value = str(text).strip().upper()
    if value.isdigit():
        value = "S" + value
    if len(value) < 2 or value[0] != "S" or not value[1:].isdigit() or int(value[1:]) < 1:
        raise ValueError(f"--slot 은 S1~S9 또는 1~9 입니다: {text!r}")
    return "S" + str(int(value[1:]))


def parse_hole(text: str) -> int:
    """'6' → 6 (hole_index 그대로), 'T7' → 8 (팀원 번호는 TEAM_T_TO_HOLE 로 바꾼다)."""
    value = str(text).strip().upper()
    if value.startswith("T"):
        number = value[1:]
        if not number.isdigit() or int(number) not in TEAM_T_TO_HOLE:
            raise ValueError(f"--hole T 번호는 T1~T9 입니다: {text!r}")
        return TEAM_T_TO_HOLE[int(number)]
    if not value.isdigit():
        raise ValueError(f"--hole 은 hole_index(0~) 또는 T1~ 입니다: {text!r}")
    index = int(value)
    if index > 127:
        raise ValueError(f"--hole {index} 가 너무 큽니다")
    return index


def parse_box(text: str) -> str:
    """' premium ' → 'PREMIUM'. BASIC·PREMIUM 이 아니면 ValueError.

    boxes.yaml 의 두 상자다. [이력] 12-02 문강호 추가
    """
    value = str(text).strip().upper()
    if value not in ("BASIC", "PREMIUM"):
        raise ValueError(f"--box 는 BASIC 또는 PREMIUM 입니다: {text!r}")
    return value


def item_for_slot(slot_id: str, products: Optional[dict]) -> str:
    """products.yaml 에서 slot_id 에 놓인 품목 코드를 찾는다. 없으면 빈 문자열."""
    for product in (products or {}).get("products") or []:
        if isinstance(product, dict) and str(product.get("slot_id", "")).upper() == slot_id:
            return str(product.get("item_code", ""))
    return ""


def result_code_names() -> Dict[int, str]:
    """ResultCode 숫자 → 이름 (예: 103 → EMPTY_GRASP)."""
    from kitting_interfaces.msg import ResultCode
    names = {}
    for name in dir(ResultCode):
        value = getattr(ResultCode, name)
        if name.isupper() and isinstance(value, int) and not isinstance(value, bool):
            names[value] = name
    return names


def _load_products() -> Optional[dict]:
    try:
        import yaml
        from ament_index_python.packages import get_package_share_directory
        path = Path(get_package_share_directory("kitting_bringup")) / "config" / "products.yaml"
        return yaml.safe_load(path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001 - 품목 이름은 로그용이라 못 찾아도 진행한다
        return None


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="pick_place",
        description="고정 자세 Pick·Place (cell.yaml SLOT_ABOVE_/SLOT_PICK_, "
                    "HOLE_ABOVE_/HOLE_PLACE_, BOX_ABOVE_/BOX_PICK_, JIG_ABOVE/JIG_PLACE)")
    parser.add_argument("--slot", help="집을 보관 자리: S1~S9 또는 1~9")
    parser.add_argument("--hole", help="놓을 구멍: hole_index 0~8 또는 T1~T9")
    parser.add_argument("--item", default="", help="품목 코드 (생략하면 products.yaml 에서 찾음)")
    parser.add_argument("--box", help="꺼낼 상자 종류: BASIC | PREMIUM (Pick SOURCE_BOX)")
    parser.add_argument("--jig", action="store_true", help="상자를 지그에 놓기 (Place TARGET_JIG)")
    parser.add_argument("--server-timeout", type=float, default=5.0,
                        help="motion_node 액션 서버를 기다리는 시간 (초)")
    return parser


class _Runner:
    """액션 하나를 보내고 피드백을 출력하며 결과를 기다린다."""

    def __init__(self, node, names: Dict[int, str]):
        self._node = node
        self._names = names
        self._current_goal = None

    def code_text(self, code: int) -> str:
        return f"{code} {self._names.get(int(code), '')}".strip()

    def send(self, client, action_name: str, goal, label: str,
             server_timeout: float) -> Tuple[bool, int]:
        import rclpy
        if not client.wait_for_server(timeout_sec=server_timeout):
            print(f"[{label}] {action_name} 서버가 없습니다. motion_node 가 켜져 있는지 확인하세요")
            return False, -1

        def on_feedback(msg):
            print(f"[{label}] 단계: {msg.feedback.stage}")

        send_future = client.send_goal_async(goal, feedback_callback=on_feedback)
        rclpy.spin_until_future_complete(self._node, send_future)
        handle = send_future.result()
        if handle is None or not handle.accepted:
            print(f"[{label}] 요청이 거부됐습니다 (다른 이동이 진행 중이거나 형식 오류)")
            return False, -1
        self._current_goal = handle
        result_future = handle.get_result_async()
        rclpy.spin_until_future_complete(self._node, result_future)
        self._current_goal = None
        result = result_future.result().result
        code = int(result.code)
        print(f"[{label}] 결과: {self.code_text(code)}")
        return code == 0, code

    def cancel(self) -> None:
        import rclpy
        if self._current_goal is None:
            return
        print("취소 요청을 보냅니다...")
        try:
            future = self._current_goal.cancel_goal_async()
            rclpy.spin_until_future_complete(self._node, future, timeout_sec=3.0)
        except Exception as exc:  # noqa: BLE001 - Ctrl+C 뒤 ROS 가 이미 닫혔을 수 있다
            print(f"취소 요청을 보내지 못했습니다: {exc}. 펜던트에서 정지하세요")


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    box_mode = bool(args.box) or bool(args.jig)
    if box_mode and (args.slot or args.hole is not None):
        print("--box·--jig 는 --slot·--hole 과 같이 쓰지 않습니다")
        return 2
    if not box_mode and not args.slot and args.hole is None:
        print("--slot 이나 --hole 중 하나는 있어야 합니다. "
              "예: --slot S1 --hole 6 / --box PREMIUM --jig")
        return 2
    try:
        slot = parse_slot(args.slot) if args.slot else None
        hole = parse_hole(args.hole) if args.hole is not None else None
        box = parse_box(args.box) if args.box else None
    except ValueError as exc:
        print(f"입력 오류: {exc}")
        return 2

    import rclpy
    from geometry_msgs.msg import Pose
    from kitting_interfaces.action import Pick, Place
    from rclpy.action import ActionClient

    rclpy.init()
    node = rclpy.create_node("pick_place_cli")
    runner = _Runner(node, result_code_names())
    try:
        if box is not None:
            goal = Pick.Goal()
            goal.source_type = Pick.Goal.SOURCE_BOX
            goal.slot_id = ""
            goal.hole_index = -1
            goal.item_code = box           # 상자 종류 (D07 7절)
            goal.top_pose = Pose()         # 상자는 늘 고정 자세(BOX_ABOVE_·BOX_PICK_)로 간다
            goal.expected_width_mm = 0.0   # 0 이면 motion_node 가 boxes.yaml 벽 두께로 판정한다
            print(f"Pick 요청: 상자 {box}")
            ok, _ = runner.send(ActionClient(node, Pick, PICK_ACTION), PICK_ACTION, goal, "Pick",
                                args.server_timeout)
            if not ok:
                if args.jig:
                    print("상자 Pick 이 성공하지 않아 지그 Place 는 보내지 않습니다.")
                return 1

        if args.jig:
            goal = Place.Goal()
            goal.target_type = Place.Goal.TARGET_JIG
            goal.hole_index = -1
            goal.slot_id = ""
            goal.target_pose = Pose()      # 지그는 늘 고정 자세(JIG_ABOVE·JIG_PLACE)로 간다
            goal.expected_width_mm = 0.0
            print("Place 요청: 지그")
            ok, _ = runner.send(ActionClient(node, Place, PLACE_ACTION), PLACE_ACTION, goal, "Place",
                                args.server_timeout)
            if not ok:
                return 1

        if slot is not None:
            item = args.item or item_for_slot(slot, _load_products())
            goal = Pick.Goal()
            goal.source_type = Pick.Goal.SOURCE_SLOT
            goal.slot_id = slot
            goal.hole_index = -1
            goal.item_code = item
            goal.top_pose = Pose()          # 비워 보내면 motion_node 가 고정 자세로 간다
            print(f"Pick 요청: slot={slot} item={item or '-'}")
            ok, _ = runner.send(ActionClient(node, Pick, PICK_ACTION), PICK_ACTION, goal, "Pick",
                                    args.server_timeout)
            if not ok:
                if hole is not None:
                    print("Pick 이 성공하지 않아 Place 는 보내지 않습니다.")
                return 1

        if hole is not None:
            goal = Place.Goal()
            goal.target_type = Place.Goal.TARGET_HOLE
            goal.hole_index = hole
            goal.target_pose = Pose()       # 비워 보내면 motion_node 가 고정 자세로 간다
            team = {v: k for k, v in TEAM_T_TO_HOLE.items()}.get(hole)
            print(f"Place 요청: hole_index={hole}" + (f" (T{team})" if team else ""))
            ok, _ = runner.send(ActionClient(node, Place, PLACE_ACTION), PLACE_ACTION, goal, "Place",
                                    args.server_timeout)
            if not ok:
                return 1
        print("완료")
        return 0
    except KeyboardInterrupt:
        runner.cancel()
        return 130
    finally:
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


if __name__ == "__main__":
    sys.exit(main())
