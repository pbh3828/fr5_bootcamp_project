from dataclasses import dataclass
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
