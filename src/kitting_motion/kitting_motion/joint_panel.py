"""joint_panel.py - j1~j6 실시간 값을 보여 주는 PyQt5 위젯.

기존 GUI 에 붙이는 방법:
    from kitting_motion.joint_panel import JointPanel, RosStatusListener
    panel = JointPanel()
    layout.addWidget(panel)
    listener = RosStatusListener("/robot/status")
    listener.status_received.connect(panel.update_status)
    listener.start()
    # 종료할 때: listener.requestInterruption(); listener.wait(2000)

단독 실행: python3 -m kitting_motion.joint_panel
"""
import json
import sys

from PyQt5.QtCore import QThread, pyqtSignal, Qt
from PyQt5.QtWidgets import (QApplication, QFrame, QGridLayout, QLabel,
                             QProgressBar, QVBoxLayout, QWidget)

from .state_bridge import TAUGHT_RANGE_DEG, JointRates, build_rows

_COLORS = {"ok": "#2e7d32", "warn": "#f9a825", "out": "#c62828", "none": "#9e9e9e"}


class JointPanel(QWidget):
    def __init__(self, ranges=TAUGHT_RANGE_DEG, margin=15.0, parent=None):
        super().__init__(parent)
        self._ranges = ranges
        self._margin = margin
        self._rates = JointRates()
        self._build_ui()

    def _build_ui(self):
        root = QVBoxLayout(self)
        self._status = QLabel("● 대기 중")
        self._status.setStyleSheet("font-weight: bold;")
        root.addWidget(self._status)

        grid = QGridLayout()
        for c, title in enumerate(("관절", "현재 (deg)", "변화 (deg/s)", "교시 범위 내 위치")):
            lab = QLabel(title)
            lab.setStyleSheet("color: #616161;")
            grid.addWidget(lab, 0, c)
        self._val, self._rate, self._bar, self._rng = [], [], [], []
        for i in range(6):
            name = QLabel(f"J{i+1}")
            val = QLabel("--")
            val.setStyleSheet("font-size: 16pt; font-family: monospace;")
            val.setMinimumWidth(110)
            val.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            rate = QLabel("--")
            rate.setStyleSheet("font-family: monospace;")
            rate.setMinimumWidth(80)
            rate.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            bar = QProgressBar()
            bar.setRange(0, 1000)
            bar.setTextVisible(False)
            bar.setFixedHeight(14)
            lo, hi = self._ranges[i]
            rng = QLabel(f"{lo:.1f} ~ {hi:.1f}")
            rng.setStyleSheet("color: #757575; font-size: 8pt;")
            grid.addWidget(name, i + 1, 0)
            grid.addWidget(val, i + 1, 1)
            grid.addWidget(rate, i + 1, 2)
            grid.addWidget(bar, i + 1, 3)
            grid.addWidget(rng, i + 1, 4)
            self._val.append(val)
            self._rate.append(rate)
            self._bar.append(bar)
            self._rng.append(rng)
        root.addLayout(grid)

        line = QFrame()
        line.setFrameShape(QFrame.HLine)
        root.addWidget(line)
        self._tcp = QLabel("TCP  --")
        self._tcp.setStyleSheet("font-family: monospace;")
        root.addWidget(self._tcp)
        self._err = QLabel("")
        self._err.setStyleSheet("color: #c62828;")
        self._err.setWordWrap(True)
        root.addWidget(self._err)

    def update_status(self, status: dict):
        """/robot/status JSON 을 dict 로 바꾼 값을 받는다."""
        connected = bool(status.get("connected"))
        if not connected:
            self._rates.reset()
            self._set_status("● 연결 끊김", "out")
        else:
            moving = status.get("motion_done") is False
            self._set_status("● 이동 중" if moving else "● 정지", "warn" if moving else "ok")

        joints = status.get("joints_deg")
        rates = self._rates.update(status.get("stamp", 0.0), joints) if joints else [0.0] * 6
        for i, row in enumerate(build_rows(status, rates, self._ranges, self._margin)):
            color = _COLORS[row["state"]]
            if row["value"] is None:
                self._val[i].setText("--")
                self._rate[i].setText("--")
                self._bar[i].setValue(0)
            else:
                self._val[i].setText(f"{row['value']:+9.3f}")
                self._rate[i].setText(f"{row['rate']:+7.2f}")
                self._bar[i].setValue(int(row["fraction"] * 1000))
            self._val[i].setStyleSheet(
                f"font-size: 16pt; font-family: monospace; color: {color};")
            self._bar[i].setStyleSheet(
                f"QProgressBar::chunk {{ background-color: {color}; }}")

        tcp = status.get("tcp")
        if tcp:
            self._tcp.setText(
                "TCP  x {x:+8.2f}  y {y:+8.2f}  z {z:+8.2f} mm   "
                "rx {rx:+7.2f}  ry {ry:+7.2f}  rz {rz:+7.2f} deg".format(**tcp))
        else:
            self._tcp.setText("TCP  --")
        self._err.setText(status.get("error", ""))

    def _set_status(self, text, state):
        self._status.setText(text)
        self._status.setStyleSheet(f"font-weight: bold; color: {_COLORS[state]};")


class RosStatusListener(QThread):
    """/robot/status 를 구독해 status_received 신호로 UI 에 넘긴다."""
    status_received = pyqtSignal(dict)

    def __init__(self, topic="/robot/status", parent=None):
        super().__init__(parent)
        self._topic = topic

    def run(self):
        import rclpy
        from std_msgs.msg import String
        own_context = not rclpy.ok()
        if own_context:
            rclpy.init()
        node = rclpy.create_node("joint_panel_listener")

        def cb(msg):
            try:
                self.status_received.emit(json.loads(msg.data))
            except ValueError:
                pass

        node.create_subscription(String, self._topic, cb, 10)
        while not self.isInterruptionRequested() and rclpy.ok():
            rclpy.spin_once(node, timeout_sec=0.1)
        node.destroy_node()
        if own_context:
            rclpy.shutdown()


def main():
    app = QApplication(sys.argv)
    panel = JointPanel()
    panel.setWindowTitle("FR5 관절 모니터")
    listener = RosStatusListener()
    listener.status_received.connect(panel.update_status)
    listener.start()
    panel.show()
    code = app.exec_()
    listener.requestInterruption()
    listener.wait(2000)
    sys.exit(code)


if __name__ == "__main__":
    main()
