"""
==============================================================================
node_base.py
가짜 노드 네 개가 함께 쓰는 바탕 클래스(FakeNodeBase)다.

[하는 일]
  1) 공통 파라미터 4개를 선언하고 읽는다.
  2) 설정(products·boxes·cell.yaml)과 시나리오 파일을 읽어 가짜 세계(World)를 만든다.
  3) 오류 주입기(Injector)를 만든다.
  4) 세계 변화를 /fake/world_event로 주고받아, 가짜 노드끼리 같은 세계를 보게 한다.
[연결]
  발행·구독  /fake/world_event (std_msgs/String, reliable, depth 50)
             가짜 노드끼리만 쓴다. C와 D는 이 토픽을 쓰지 않는다 (제안).
[설정] 파라미터 (launch 파일 kitting.launch.py가 넘긴다)
  config_dir         products.yaml, boxes.yaml, cell.yaml이 있는 폴더
                     (default: "" → kitting_bringup 설치 폴더의 config)
  scenario_file      시나리오 파일 전체 경로
                     (default: "" → kitting_bringup의 fake_scenarios/basic_ok.yaml)
  inject_case        주입할 사례 번호, 예: P5 (default: "" → 시나리오의 inject.case)
  inject_at_attempt  대상 호출의 몇 번째에서 주입할지 (default: 1)
[근거] D06 9절 (실행 모드와 오류 주입), D03 FR-705
[설계서와의 차이] /fake/world_event는 설계서에 없는 가짜 전용 토픽이다 (제안).
==============================================================================
"""

from __future__ import annotations

import os
import threading
from typing import Any

from ament_index_python.packages import get_package_share_directory
from rclpy.node import Node
from std_msgs.msg import String

from kitting_fake.fake_config import FakeConfig, load_fake_config
from kitting_fake.injector import Injector
from kitting_fake.scenario import (
    Scenario,
    World,
    WorldError,
    apply_event,
    build_world,
    decode_event,
    encode_event,
    load_scenario,
    make_event,
)

#: 가짜 노드끼리 세계 변화를 알리는 토픽 (제안)
WORLD_EVENT_TOPIC = "/fake/world_event"
#: 파라미터가 비었을 때 설정과 시나리오를 찾는 패키지
BRINGUP_PACKAGE = "kitting_bringup"
#: scenario_file 파라미터가 비었을 때 쓰는 시나리오
DEFAULT_SCENARIO = "basic_ok.yaml"


class FakeNodeBase(Node):
    """가짜 노드의 공통 부분. fake_vision, fake_motion, fake_webcam, fake_cmd_server가 상속한다."""

    def __init__(self, node_name: str) -> None:
        """
        [인자] node_name: 노드 이름 (fake_vision 등, D06 9.1)
        [예외] FakeConfigError, ScenarioError, InjectorError: 파일이나 값이 틀리면
               노드를 시작하지 않는다. 이유는 예외 문구에 있다.
        """
        super().__init__(node_name)

        # ---------------- 파라미터 ----------------
        self.declare_parameter("config_dir", "")
        self.declare_parameter("scenario_file", "")
        self.declare_parameter("inject_case", "")
        self.declare_parameter("inject_at_attempt", 1)

        config_dir = str(self.get_parameter("config_dir").value or "")
        scenario_file = str(self.get_parameter("scenario_file").value or "")
        if not config_dir or not scenario_file:
            # ros2 run으로 혼자 띄울 때를 위해 kitting_bringup 설치 폴더에서 찾는다.
            share = get_package_share_directory(BRINGUP_PACKAGE)
            config_dir = config_dir or os.path.join(share, "config")
            scenario_file = scenario_file or os.path.join(share, "fake_scenarios", DEFAULT_SCENARIO)

        # ---------------- 설정과 시나리오 ----------------
        #: 설정 (products·boxes·cell.yaml에서 가짜 노드가 쓰는 값)
        self.cfg: FakeConfig = load_fake_config(config_dir)
        if self.cfg.null_keys:
            self.get_logger().warn(
                "cell.yaml·boxes.yaml 실측 전 값(null)을 0.0으로 읽음 (임시): "
                + ", ".join(self.cfg.null_keys)
            )
        #: 시나리오 (시작 상태)
        self.scenario: Scenario = load_scenario(scenario_file)
        #: 가짜 세계 (실행 중 상태). 바꿀 때는 change_world()를 쓴다
        self.world: World = build_world(self.scenario, self.cfg)
        #: 세계를 읽고 쓸 때 잡는 잠금. fake_motion은 여러 스레드에서 세계를 건드린다.
        #: RLock: 같은 스레드가 두 번 잡아도 멈추지 않는 잠금
        self.world_lock = threading.RLock()

        # ---------------- 오류 주입 ----------------
        inject_case = str(self.get_parameter("inject_case").value or "")
        inject_at = int(self.get_parameter("inject_at_attempt").value or 1)
        if not inject_case:
            # launch 인자가 비었으면 시나리오 파일의 기본 주입을 쓴다.
            inject_case = self.scenario.inject_case
            inject_at = self.scenario.inject_at_attempt
        #: 오류 주입기. 콜백에서 self.injector.check(TARGET_*)로 묻는다
        self.injector = Injector(inject_case, inject_at)

        # ---------------- 세계 이벤트 ----------------
        self._world_pub = self.create_publisher(String, WORLD_EVENT_TOPIC, 50)
        self._world_sub = self.create_subscription(
            String, WORLD_EVENT_TOPIC, self._on_world_event, 50
        )

        self.get_logger().info(
            f"가짜 노드 시작: 시나리오 {self.scenario.name}, "
            f"주입 사례 {inject_case or '없음'} (대상 호출 {inject_at}번째)"
        )

    def change_world(self, op: str, **kwargs: Any) -> None:
        """세계를 바꾸고 다른 가짜 노드에 알린다.

        [호출] 가짜 노드의 서비스·액션 콜백 (집기, 놓기, 검사 오류 주입)
        [인자] op: 동작 이름 (scenario.OP_*), kwargs: 그 동작의 인자
        [예외] WorldError: 할 수 없는 동작. 이때는 알리지 않는다.
        """
        event = make_event(op, **kwargs)
        # with: 블록을 나갈 때 잠금을 자동으로 푸는 문법
        with self.world_lock:
            apply_event(self.world, event)
        msg = String()
        msg.data = encode_event(self.get_name(), event)
        self._world_pub.publish(msg)

    def _on_world_event(self, msg: String) -> None:
        """다른 가짜 노드가 바꾼 세계를 내 세계에도 적용한다.

        [호출] /fake/world_event를 받을 때마다
        """
        try:
            src, event = decode_event(msg.data)
        except ValueError as exc:
            self.get_logger().error(f"세계 이벤트를 읽지 못함: {exc}")
            return
        if src == self.get_name():
            # 내가 보낸 이벤트는 change_world에서 이미 적용했다.
            return
        try:
            with self.world_lock:
                apply_event(self.world, event)
        except WorldError as exc:
            # 노드마다 세계가 어긋났다는 뜻이다. 가짜 노드를 모두 다시 띄운다.
            self.get_logger().error(f"세계 이벤트 적용 실패 ({src}: {event}): {exc}")
