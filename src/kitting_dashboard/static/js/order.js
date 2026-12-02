const basicOrder = document.querySelector('#basic-order');
const setHelp = document.querySelector('.set-help');
const groups = [...basicOrder.querySelectorAll('.quantity-group')];
function quantity(input) {
  const value = Number(input.value);
  return Number.isFinite(value) ? Math.max(0, Math.trunc(value)) : 0;
}
function refreshQuantities() {
  document.querySelector('#selection-confirmation').hidden = true;
  let total = 0;
  let complete = true;
  groups.forEach(group => {
    const limit = Number(group.dataset.limit);
    const inputs = [...group.querySelectorAll('input')];
    const sum = inputs.reduce((count, input) => count + quantity(input), 0);
    total += sum;
    complete = complete && sum === limit;
    group.classList.toggle('is-complete', sum === limit);
    group.querySelector('.quantity-total').textContent = sum === limit
      ? `${sum} / ${limit}개 · 선택 완료`
      : `${sum} / ${limit}개 · ${limit - sum}개 더 선택해 주세요`;
    inputs.forEach(input => {
      if (input.dataset.unused) {  // 사용 안 하는 품목(들기름 2x2_blue, 12-02): 항상 0개, 버튼 막음
        input.value = '0';
        input.parentElement.querySelectorAll('button').forEach(button => { button.disabled = true; });
        return;
      }
      input.max = String(limit - sum + quantity(input));
      const buttons = input.parentElement.querySelectorAll('button');
      buttons[0].disabled = quantity(input) === 0;
      buttons[1].disabled = sum >= limit;
    });
  });
  document.querySelector('#confirm-selection').disabled = !complete;
  document.querySelector('#selection-count').textContent = complete
    ? '총 9개 · 구성 선택 완료' : `${total} / 9개 선택`;
}
function changeQuantity(input, value) {
  if (input.dataset.unused) return;
  const group = input.closest('.quantity-group');
  const others = [...group.querySelectorAll('input')]
    .filter(other => other !== input).reduce((sum, other) => sum + quantity(other), 0);
  const safeValue = Number.isFinite(value) ? Math.trunc(value) : 0;
  input.value = String(Math.max(0, Math.min(Number(group.dataset.limit) - others, safeValue)));
  document.querySelector('#order-status').hidden = true;  // 선택을 바꾸면 이전 주문 응답을 지운다
  refreshQuantities();
}
const setConfigurations = {
  basic: { title: '베이직 구성', limits: [6, 2, 1] },
  premium: { title: '프리미엄 구성', limits: [3, 4, 2] },
};
const savedQuantities = {};
let activeSet = null;
document.querySelectorAll('input[name="order-set"]').forEach(input => {
  input.addEventListener('change', () => {
    if (activeSet) {
      savedQuantities[activeSet] = groups.map(group =>
        [...group.querySelectorAll('input')].map(quantity));
    }
    activeSet = input.value;
    const config = setConfigurations[activeSet];
    basicOrder.hidden = false;
    setHelp.hidden = true;
    basicOrder.querySelector('.order-section-heading h2').textContent = config.title;
    basicOrder.querySelector('.order-description').textContent =
      `상품별 수량을 선택해 주세요. 참치 ${config.limits[0]}개 · 햄 ${config.limits[1]}개 · 기름 ${config.limits[2]}개`;
    groups.forEach((group, index) => {
      group.dataset.limit = String(config.limits[index]);
      group.querySelector('[data-group-target]').textContent = `총 ${config.limits[index]}개`;
      [...group.querySelectorAll('input')].forEach((field, productIndex) => {
        field.value = field.dataset.unused ? '0' : String(savedQuantities[activeSet]?.[index]?.[productIndex] ?? 0);
      });
    });
    refreshQuantities();
  });
});
basicOrder.addEventListener('click', event => {
  const button = event.target.closest('button[data-step]');
  if (!button) return;
  const input = button.parentElement.querySelector('input');
  changeQuantity(input, quantity(input) + Number(button.dataset.step));
});
basicOrder.addEventListener('input', event => {
  if (event.target.matches('input[type="number"]')) {
    changeQuantity(event.target, Number(event.target.value));
  }
});
basicOrder.addEventListener('reset', () => setTimeout(refreshQuantities, 0));
// 선택 완료 → 작업관리자(C)에 주문을 넣는다 (/api/orders → /order/submit, D11 4절).
// 화면은 로봇을 직접 움직이지 않는다. 집기·놓기는 C 가 모션 노드(B)에 시킨다.
const orderStatus = document.querySelector('#order-status');
let submitting = false;
function showOrderStatus(text, tone) {
  orderStatus.textContent = text;
  orderStatus.dataset.tone = tone;
  orderStatus.hidden = false;
}
basicOrder.addEventListener('submit', async event => {
  event.preventDefault();
  const button = document.querySelector('#confirm-selection');
  if (button.disabled || submitting || !activeSet) return;
  const task = window.kittingTask || {};
  if (!task.alive) {
    showOrderStatus('작업관리자(kitting_task_manager)가 실행 중이 아닙니다. bringup 상태를 확인해 주세요.', 'error');
    return;
  }
  if (task.state && task.state !== 'IDLE') {
    showOrderStatus('지금은 주문을 받을 수 없습니다. 진행 중인 작업이 끝난 뒤 다시 넣으세요.', 'error');
    return;
  }
  const fields = groups.flatMap(group => [...group.querySelectorAll('input')]).filter(field => !field.dataset.unused);
  const quantities = Object.fromEntries(fields.map(field => [field.dataset.item, quantity(field)]));
  const summary = fields.filter(field => quantity(field) > 0)
    .map(field => `${document.querySelector(`label[for="${field.id}"]`).textContent} ${quantity(field)}개`);
  const title = setConfigurations[activeSet].title;
  if (!window.confirm(`${title} (${summary.join(', ')})\n\n이 구성으로 주문을 넣을까요? 로봇이 보관대에서 블록을 집어 상자에 넣기 시작합니다.`)) return;

  submitting = true;
  button.disabled = true;
  showOrderStatus('주문을 보내는 중입니다…', 'pending');
  try {
    const response = await fetch('/api/orders', {
      method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({set: activeSet, quantities}),
    });
    const reply = await response.json();
    showOrderStatus(reply.message || '응답을 해석할 수 없습니다.', reply.ok ? 'ok' : 'error');
    if (reply.ok) document.querySelector('#task-title')?.scrollIntoView({behavior: 'smooth', block: 'start'});
  } catch {
    showOrderStatus('서버가 응답하지 않습니다. 잠시 뒤 다시 누르세요.', 'error');
  } finally {
    submitting = false;
    refreshQuantities();
  }
});
refreshQuantities();
