"""cell.yaml의 wrist3_link → flange → tcp 정적 TF를 발행한다."""

import math
from dataclasses import dataclass
from typing import Any, Dict, Optional, Tuple

from .pose_conv import Quaternion, quaternion_from_rpy


class TcpTfConfigError(ValueError):
    """flange 또는 tcp TF 설정이 잘못된 경우다."""


@dataclass(frozen=True)
class StaticTransformSpec:
    parent: str
    child: str
    xyz_m: Tuple[float, float, float]
    quaternion: Quaternion


def _name(value: Any, where: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise TcpTfConfigError(f"{where}: 비어 있지 않은 문자열이 필요합니다")
    return value.strip()


def _three_numbers(value: Any, where: str) -> Tuple[float, float, float]:
    if not isinstance(value, (list, tuple)) or len(value) != 3:
        raise TcpTfConfigError(f"{where}: 숫자 3개가 필요합니다")
    if any(
        isinstance(item, bool) or not isinstance(item, (int, float))
        for item in value
    ):
        raise TcpTfConfigError(f"{where}: 숫자 3개가 필요합니다")
    return tuple(float(item) for item in value)


def _spec(
    section: Dict[str, Any],
    *,
    parent_key: str,
    child: str,
    where: str,
) -> StaticTransformSpec:
    parent = _name(section.get(parent_key), f"{where}.{parent_key}")
    child_name = _name(child, f"{where}.child")
    if parent == child_name:
        raise TcpTfConfigError(f"{where}: parent와 child가 같습니다: {parent}")

    xyz_mm = _three_numbers(section.get("xyz_mm"), f"{where}.xyz_mm")
    rpy_deg = _three_numbers(section.get("rpy_deg"), f"{where}.rpy_deg")
    quaternion = quaternion_from_rpy(
        *(math.radians(value) for value in rpy_deg)
    )
    return StaticTransformSpec(
        parent=parent,
        child=child_name,
        xyz_m=tuple(value / 1000.0 for value in xyz_mm),
        quaternion=quaternion,
    )


def parse_tcp_tf_config(
    cell_config: Dict[str, Any],
) -> Tuple[StaticTransformSpec, Optional[StaticTransformSpec]]:
    """cell.yaml에서 flange와 tcp TF를 읽는다.

    ``tcp.parent_link``가 null이면 문서 약속대로 tcp TF만 생략한다.
    """
    flange = cell_config.get("flange")
    tcp = cell_config.get("tcp")
    if not isinstance(flange, dict):
        raise TcpTfConfigError("cell.yaml: flange 설정 묶음이 필요합니다")
    if not isinstance(tcp, dict):
        raise TcpTfConfigError("cell.yaml: tcp 설정 묶음이 필요합니다")

    flange_name = _name(flange.get("name"), "cell.yaml: flange.name")
    flange_spec = _spec(
        flange,
        parent_key="parent_link",
        child=flange_name,
        where="cell.yaml: flange",
    )

    if tcp.get("parent_link") is None:
        return flange_spec, None
    tcp_spec = _spec(
        tcp,
        parent_key="parent_link",
        child="tcp",
        where="cell.yaml: tcp",
    )
    if tcp_spec.parent != flange_name:
        raise TcpTfConfigError(
            "cell.yaml: tcp.parent_link는 flange.name과 같아야 합니다 "
            f"({tcp_spec.parent!r} != {flange_name!r})"
        )
    return flange_spec, tcp_spec


class TcpTfPublisher:
    """정적 TF를 한 번 보내고 broadcaster 수명을 유지한다."""

    def __init__(self, node, cell_config: Dict[str, Any]):
        from geometry_msgs.msg import TransformStamped
        from tf2_ros import StaticTransformBroadcaster

        flange, tcp = parse_tcp_tf_config(cell_config)
        self._node = node
        self._broadcaster = StaticTransformBroadcaster(node)
        specs = [flange] + ([tcp] if tcp is not None else [])
        messages = []
        for spec in specs:
            message = TransformStamped()
            message.header.stamp = node.get_clock().now().to_msg()
            message.header.frame_id = spec.parent
            message.child_frame_id = spec.child
            (
                message.transform.translation.x,
                message.transform.translation.y,
                message.transform.translation.z,
            ) = spec.xyz_m
            (
                message.transform.rotation.x,
                message.transform.rotation.y,
                message.transform.rotation.z,
                message.transform.rotation.w,
            ) = spec.quaternion
            messages.append(message)

        self._broadcaster.sendTransform(messages)
        node.get_logger().info(
            "정적 TF 발행: "
            + ", ".join(f"{spec.parent} -> {spec.child}" for spec in specs)
        )
