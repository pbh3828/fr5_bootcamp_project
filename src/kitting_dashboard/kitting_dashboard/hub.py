"""
==============================================================================
hub.py
토픽에서 온 값을 연결된 모든 브라우저에 나눠 주고, 마지막 값을 기억한다.

서버 → 브라우저  {"type": "state" | "event" | "prompt" | "inventory" | "robot" | "report",
                  "data": { 메시지 필드 그대로 }}

하는 일은 세 가지다 (D11 9.2).
  1) 브라우저가 연결하면 마지막 state, prompt, inventory, robot 을 곧바로 보낸다.
     (서버를 껐다 켜거나 화면을 새로 열어도 상태와 버튼 창이 돌아온다, 시험 GT-4)
  2) /robot/status(10 Hz)는 초당 2번까지만 보낸다.
  3) 재고표에 마지막 전체 재고파악 시각(last_full_scan)을 붙인다 (D11 7.2 의 표시용).

[순서] ROS 콜백(rclpy 스레드) → publish_threadsafe() → 웹 서버의 asyncio 루프 →
       브라우저마다 하나씩 있는 줄(asyncio.Queue) → web.py 가 꺼내 WebSocket 으로 보냄
[!] ROS 콜백과 웹 서버는 서로 다른 스레드에서 돈다. 다른 스레드에서는 반드시
    publish_threadsafe() 를 쓴다. publish() 는 웹 서버 루프 안에서만 부른다.
[사용] hub = Hub();  hub.attach_loop(loop);  hub.publish_threadsafe("state", data)
[근거] D11 2.3·9.2, 시험 GT-4
[설계서와의 차이] inventory 의 data 에 last_full_scan 필드를 더했다 (제안). 메시지에는
    없는 값이지만, 일부 자리만 다시 본 뒤에도 '마지막 재고파악' 시각을 보이려면 필요하다.
==============================================================================
"""

from __future__ import annotations

import asyncio
import threading
import time
from typing import Any, Callable

# ---------------- 메시지 종류 (D11 9.2) ----------------
TYPE_STATE = "state"
TYPE_EVENT = "event"
TYPE_PROMPT = "prompt"
TYPE_INVENTORY = "inventory"
TYPE_ROBOT = "robot"
TYPE_REPORT = "report"

#: 연결하자마자 보내는 종류와 순서 (D11 9.2). event 와 report 는 기억하지 않는다.
#: (지난 이벤트는 화면이 GET /api/events 로 SQLite 에서 읽는다, D11 5.3)
LATCHED_TYPES: tuple[str, ...] = (TYPE_STATE, TYPE_PROMPT, TYPE_INVENTORY, TYPE_ROBOT)

#: 브라우저 하나의 줄에 쌓아 둘 수 있는 메시지 수. 넘치면 가장 오래된 것을 버린다.
#: (멈춘 브라우저 하나 때문에 서버 메모리가 늘지 않게 한다)
QUEUE_SIZE = 200


class Throttle:
    """정해진 간격보다 자주 오는 것을 걸러 낸다 (/robot/status 를 초당 2번으로)."""

    def __init__(self, min_interval_s: float, clock: Callable[[], float] = time.monotonic) -> None:
        #: 두 번 보내는 사이의 최소 간격 (s). 0.5 면 초당 2번
        self.min_interval_s = float(min_interval_s)
        #: 지금 시각을 주는 함수 (s). 시험에서 가짜 시계를 넣는다
        self._clock = clock
        #: 마지막으로 통과시킨 시각. 아직 없으면 None
        self._last: float | None = None

    def allow(self) -> bool:
        """지금 하나를 보내도 되면 True 를 돌려주고 시각을 기억한다."""
        now = self._clock()
        if self._last is not None and now - self._last < self.min_interval_s:
            return False
        self._last = now
        return True


class Hub:
    """토픽 값을 브라우저들에 나눠 주는 곳."""

    def __init__(self, robot_min_interval_s: float = 0.5) -> None:
        #: 종류별 마지막 값 {"state": {...}, ...}. LATCHED_TYPES 만 담는다
        self.last: dict[str, dict[str, Any]] = {}
        #: 마지막 전체 재고파악(full_scan=true) 재고표의 시각 (UTC ISO). 없으면 ""
        self.last_full_scan: str = ""
        #: 브라우저마다 하나씩 있는 줄
        self._queues: set[asyncio.Queue[dict[str, Any]]] = set()
        #: 웹 서버의 asyncio 루프. 서버가 뜨기 전에는 None
        self._loop: asyncio.AbstractEventLoop | None = None
        #: last 를 두 스레드가 함께 만지므로 잠근다
        self._lock = threading.Lock()
        #: /robot/status 를 초당 2번까지만 보내기 위한 거름 (D11 9.2)
        self._robot_throttle = Throttle(robot_min_interval_s)

    # ---------------- 웹 서버 쪽 ----------------
    def attach_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        """웹 서버가 뜬 뒤 그 루프를 알려 준다. 이때부터 브라우저로 나간다."""
        self._loop = loop

    def subscribe(self) -> asyncio.Queue[dict[str, Any]]:
        """브라우저 하나가 연결했을 때 부른다. 마지막 값들이 미리 담긴 줄을 돌려준다.

        [호출] web.py 의 /ws 가 연결을 받을 때 (웹 서버 루프 안에서)
        [반환] 줄. 맨 앞에 마지막 state, prompt, inventory, robot 이 차례로 들어 있다
        """
        queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=QUEUE_SIZE)
        with self._lock:  # with: 블록을 나갈 때 잠금을 자동으로 푼다
            for kind in LATCHED_TYPES:
                if kind in self.last:
                    queue.put_nowait({"type": kind, "data": self.last[kind]})
            self._queues.add(queue)
        return queue

    def unsubscribe(self, queue: asyncio.Queue[dict[str, Any]]) -> None:
        """브라우저 연결이 끊겼을 때 그 줄을 치운다."""
        with self._lock:
            self._queues.discard(queue)

    @property  # @property: 함수를 속성처럼 읽게 한다 (hub.client_count)
    def client_count(self) -> int:
        """지금 연결된 브라우저 수."""
        return len(self._queues)

    # ---------------- 보내기 ----------------
    def _remember(self, kind: str, data: dict[str, Any]) -> dict[str, Any]:
        """마지막 값을 기억하고, 보낼 data 를 돌려준다 (재고표에는 last_full_scan 을 붙인다)."""
        with self._lock:
            if kind == TYPE_INVENTORY:
                if data.get("full_scan"):
                    self.last_full_scan = data.get("stamp", "") or self.last_full_scan
                data = {**data, "last_full_scan": self.last_full_scan}  # 사본에 붙인다
            if kind in LATCHED_TYPES:
                self.last[kind] = data
        return data

    def publish(self, kind: str, data: dict[str, Any]) -> None:
        """값 하나를 기억하고 모든 브라우저의 줄에 넣는다.

        [호출] 웹 서버 루프 안에서만. 다른 스레드에서는 publish_threadsafe 를 쓴다
        [주의] robot 은 초당 2번을 넘으면 기억만 하고 보내지 않는다. 새로 연결한 브라우저는
               늘 가장 최근 값을 받는다.
        """
        self._fan_out(kind, self._remember(kind, data))

    def _fan_out(self, kind: str, data: dict[str, Any]) -> None:
        """모든 줄에 메시지를 넣는다. 줄이 가득 찼으면 가장 오래된 것을 버린다."""
        if kind == TYPE_ROBOT and not self._robot_throttle.allow():
            return
        message = {"type": kind, "data": data}
        for queue in list(self._queues):
            if queue.full():
                queue.get_nowait()
            queue.put_nowait(message)

    def publish_threadsafe(self, kind: str, data: dict[str, Any]) -> None:
        """다른 스레드(ROS 콜백)에서 값 하나를 보낸다.

        [호출] node.py 의 토픽 콜백이 메시지를 받을 때마다
        [주의] 웹 서버가 아직 안 떴으면 기억만 한다. transient local 토픽은 노드가 뜨자마자
               마지막 값이 오므로 이 경우가 실제로 생긴다.
        """
        data = self._remember(kind, data)
        loop = self._loop
        if loop is not None and not loop.is_closed():
            # call_soon_threadsafe: 다른 스레드에서 asyncio 루프에 일을 맡기는 안전한 방법
            loop.call_soon_threadsafe(self._fan_out, kind, data)
