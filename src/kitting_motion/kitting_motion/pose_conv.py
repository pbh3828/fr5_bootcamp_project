"""FAIRINO 자세와 ROS 쿼터니언 변환에 쓰는 순수 함수다."""

import math
from dataclasses import dataclass
from typing import Sequence, Tuple


Quaternion = Tuple[float, float, float, float]


@dataclass(frozen=True)
class PoseMM:
    x: float
    y: float
    z: float
    rx: float
    ry: float
    rz: float

    def as_tuple(self):
        return (self.x, self.y, self.z, self.rx, self.ry, self.rz)


def normalize_quaternion(quaternion: Sequence[float]) -> Quaternion:
    """[x, y, z, w] 쿼터니언을 단위 길이로 만든다."""
    if len(quaternion) != 4:
        raise ValueError("쿼터니언은 [x, y, z, w] 네 값이어야 합니다")
    x, y, z, w = (float(value) for value in quaternion)
    norm = math.sqrt(x * x + y * y + z * z + w * w)
    if norm <= 1.0e-12:
        raise ValueError("길이가 0인 쿼터니언은 사용할 수 없습니다")
    return (x / norm, y / norm, z / norm, w / norm)


def quaternion_multiply(left: Sequence[float], right: Sequence[float]) -> Quaternion:
    """[x, y, z, w] 순서의 두 회전을 합성한다."""
    lx, ly, lz, lw = normalize_quaternion(left)
    rx, ry, rz, rw = normalize_quaternion(right)
    return normalize_quaternion(
        (
            lw * rx + lx * rw + ly * rz - lz * ry,
            lw * ry - lx * rz + ly * rw + lz * rx,
            lw * rz + lx * ry - ly * rx + lz * rw,
            lw * rw - lx * rx - ly * ry - lz * rz,
        )
    )


def quaternion_inverse(quaternion: Sequence[float]) -> Quaternion:
    """단위 쿼터니언의 역회전을 반환한다."""
    x, y, z, w = normalize_quaternion(quaternion)
    return (-x, -y, -z, w)


def quaternion_rotate(
    quaternion: Sequence[float], vector: Sequence[float]
) -> Tuple[float, float, float]:
    """쿼터니언 회전을 3차원 벡터에 적용한다."""
    if len(vector) != 3:
        raise ValueError("벡터는 세 값이어야 합니다")
    x, y, z, w = normalize_quaternion(quaternion)
    vx, vy, vz = (float(value) for value in vector)

    # q * v * q^-1을 벡터 전용 식으로 계산한다.
    tx = 2.0 * (y * vz - z * vy)
    ty = 2.0 * (z * vx - x * vz)
    tz = 2.0 * (x * vy - y * vx)
    return (
        vx + w * tx + (y * tz - z * ty),
        vy + w * ty + (z * tx - x * tz),
        vz + w * tz + (x * ty - y * tx),
    )


def quaternion_from_rpy(roll: float, pitch: float, yaw: float) -> Quaternion:
    """고정축 roll·pitch·yaw(rad)를 ROS [x, y, z, w]로 변환한다."""
    cr, sr = math.cos(roll / 2.0), math.sin(roll / 2.0)
    cp, sp = math.cos(pitch / 2.0), math.sin(pitch / 2.0)
    cy, sy = math.cos(yaw / 2.0), math.sin(yaw / 2.0)
    return normalize_quaternion(
        (
            sr * cp * cy - cr * sp * sy,
            cr * sp * cy + sr * cp * sy,
            cr * cp * sy - sr * sp * cy,
            cr * cp * cy + sr * sp * sy,
        )
    )
