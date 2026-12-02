"""작업관리자(C)와 주고받는 값을 화면용으로 정리한다 (D07 5.2·6.4, D11 4절).

[하는 일]
  - 화면에서 고른 품목 수량을 SubmitOrder 의 구멍별 items 로 바꾼다 (boxes.yaml 기준).
  - /task/state, /task/prompt, /task/event, /inventory/state 의 마지막 값을 보관한다.
[!] 대시보드는 로봇을 직접 움직이지 않는다. 주문은 /order/submit 으로 C 에 넘기고,
    실제 집기·놓기(Pick·Place)는 C 가 B(kitting_motion)에 시킨다 (D06, D11 2절).
이 파일은 rclpy 없이 시험할 수 있게 ROS 메시지를 dict 로만 다룬다.
"""
from collections import deque
import threading
import time

# 화면의 세트 이름 → boxes.yaml 의 box_type
SET_TO_BOX = {'basic': 'BASIC', 'premium': 'PREMIUM'}

# TaskState.state 숫자 → 이름 (D07 5.2)
TASK_STATES = {0: 'IDLE', 1: 'RUNNING', 2: 'WAITING_OPERATOR', 3: 'WAITING_RESTOCK',
               4: 'SCANNING_INVENTORY', 5: 'DONE', 6: 'ABORTED'}
EVENT_LEVELS = {0: 'INFO', 1: 'WARN', 2: 'CRITICAL', 3: 'HALT'}
STOCK_LEVELS = {0: 'OK', 1: 'WARN', 2: 'CRITICAL', 3: 'EMPTY', 4: 'UNKNOWN'}

# SubmitOrder 응답 코드 → 화면 문장 (D11 4.3)
ORDER_MESSAGES = {
    0: '주문 {order_id}을 받았습니다. 작업을 시작합니다.',
    401: '주문을 받을 수 없습니다: {reason}',
    402: '재고가 없는 품목이 있습니다: {reason}. 보충하고 재고파악을 하거나 다른 품목을 고르세요.',
    403: '지금은 주문을 받을 수 없습니다. 진행 중인 작업이 끝난 뒤 다시 넣으세요.',
}
NO_REPLY_MESSAGE = '서버가 응답하지 않습니다. 잠시 뒤 다시 누르세요.'


class OrderError(ValueError):
    """화면 선택이 상자 구성과 맞지 않는다 (C 에 보내기 전에 막는다)."""


def build_order_items(box_type, quantities, boxes, products):
    """품목별 수량을 구멍별 OrderItem 목록으로 바꾼다.

    같은 크기의 구멍을 hole_index 순서로 채운다. 품목 순서는 quantities 순서를 따른다.
    boxes: boxes.yaml 의 'boxes' 값, products: products.yaml 의 'products' 목록.
    반환: [{'hole_index': int, 'item_code': str}, ...] (hole_index 오름차순, 빠짐 없음)
    """
    box = boxes.get(box_type)
    if box is None:
        raise OrderError(f'없는 상자 종류입니다: {box_type}')
    size_of = {product['item_code']: product['size'] for product in products}

    wanted = {}  # 크기 → 그 크기 품목 코드를 개수만큼 나열한 목록
    for item_code, count in quantities.items():
        if item_code not in size_of:
            if count == 0:
                continue  # 화면에만 남은 품목(예: 사용 안 하는 들기름 2x2_blue)이 0개면 무시한다 (12-02)
            raise OrderError(f'없는 품목입니다: {item_code}')
        if not isinstance(count, int) or isinstance(count, bool) or count < 0:
            raise OrderError(f'수량이 올바르지 않습니다: {item_code}={count}')
        wanted.setdefault(size_of[item_code], []).extend([item_code] * count)

    holes = sorted(box['holes'], key=lambda hole: hole['hole_index'])
    free = {}  # 크기 → 그 크기 구멍 번호 목록
    for hole in holes:
        free.setdefault(hole['hole_size'], []).append(hole['hole_index'])

    for size in set(wanted) | set(free):
        need, have = len(wanted.get(size, [])), len(free.get(size, []))
        if need != have:
            raise OrderError(f'{box_type} 상자의 {size} 구멍은 {have}개인데 {need}개를 골랐습니다.')

    items = []
    for size, codes in wanted.items():
        items.extend({'hole_index': index, 'item_code': code}
                     for index, code in zip(free[size], codes))
    return sorted(items, key=lambda item: item['hole_index'])


def order_message(code, order_id='', reason=''):
    template = ORDER_MESSAGES.get(code, '주문 응답 코드 {code}: {reason}')
    return template.format(code=code, order_id=order_id, reason=reason or '이유 없음')


def _stamp(header):
    stamp = getattr(header, 'stamp', None)
    return stamp.sec + stamp.nanosec * 1e-9 if stamp is not None else None


def task_state_to_dict(msg):
    return dict(state=TASK_STATES.get(msg.state, str(msg.state)), order_id=msg.order_id,
                box_type=msg.box_type, phase=int(msg.phase), step=msg.step,
                current_hole=int(msg.current_hole), current_item=msg.current_item,
                attempt=int(msg.attempt), max_attempts=int(msg.max_attempts),
                done_holes=int(msg.done_holes), total_holes=int(msg.total_holes),
                last_code=int(msg.last_code), text=msg.text,
                hole_status=[int(value) for value in msg.hole_status])


def prompt_to_dict(msg):
    return dict(active=bool(msg.active), prompt_id=msg.prompt_id, code=int(msg.code),
                case_id=msg.case_id, text=msg.text, allowed=list(msg.allowed),
                need_area_clear_check=bool(msg.need_area_clear_check))


def event_to_dict(msg):
    return dict(time=_stamp(msg.header), level=EVENT_LEVELS.get(msg.level, str(msg.level)),
                order_id=msg.order_id, code=int(msg.code), case_id=msg.case_id,
                text=msg.text, popup=bool(msg.popup))


def inventory_to_dict(msg):
    return dict(time=_stamp(msg.header), full_scan=bool(msg.full_scan),
                slots=[dict(slot_id=slot.slot_id, item_code=slot.item_code,
                            count=int(slot.count), capacity=int(slot.capacity),
                            level=STOCK_LEVELS.get(slot.level, str(slot.level)))
                       for slot in msg.slots])


class TaskStore:
    """C 가 발행한 마지막 상태들을 보관한다. ROS 스레드가 쓰고 웹 서버가 읽는다."""

    def __init__(self, max_events=100, clock=time.time):
        self.lock = threading.Lock()
        self.clock = clock
        self.state = None
        self.prompt = None
        self.inventory = None
        self.events = deque(maxlen=max_events)
        self.received_at = None
        self.link = 'WAITING'  # WAITING | CONNECTED | UNAVAILABLE
        self.detail = ''

    def set_link(self, link, detail=''):
        with self.lock:
            self.link, self.detail = link, detail

    def _touch(self):
        self.received_at = self.clock()

    def set_state(self, value):
        with self.lock:
            self.state = value
            self._touch()

    def set_prompt(self, value):
        with self.lock:
            self.prompt = value
            self._touch()

    def set_inventory(self, value):
        with self.lock:
            self.inventory = value
            self._touch()

    def add_event(self, value):
        with self.lock:
            if value.get('time') is None:
                value['time'] = self.clock()
            self.events.append(value)
            self._touch()

    def snapshot(self, stale_s=3.0):
        with self.lock:
            age = None if self.received_at is None else self.clock() - self.received_at
            # /task/state 는 1초마다 다시 오므로 stale_s 넘게 조용하면 C 가 없는 것으로 본다
            alive = age is not None and age <= stale_s
            return dict(link=self.link, detail=self.detail, task_manager_alive=alive,
                        age_s=age, state=self.state, prompt=self.prompt,
                        inventory=self.inventory, events=list(self.events)[::-1])
