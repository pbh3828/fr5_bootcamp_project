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
  const group = input.closest('.quantity-group');
  const others = [...group.querySelectorAll('input')]
    .filter(other => other !== input).reduce((sum, other) => sum + quantity(other), 0);
  const safeValue = Number.isFinite(value) ? Math.trunc(value) : 0;
  input.value = String(Math.max(0, Math.min(Number(group.dataset.limit) - others, safeValue)));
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
        field.value = String(savedQuantities[activeSet]?.[index]?.[productIndex] ?? 0);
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
basicOrder.addEventListener('submit', event => {
  event.preventDefault();
  if (document.querySelector('#confirm-selection').disabled) return;
  const summary = groups.flatMap(group => [...group.querySelectorAll('input')]
    .filter(field => quantity(field) > 0)
    .map(field => `${document.querySelector(`label[for="${field.id}"]`).textContent} ${quantity(field)}개`));
  const confirmation = document.querySelector('#selection-confirmation');
  confirmation.textContent = `${setConfigurations[activeSet].title} 선택 완료: ${summary.join(', ')}. 실제 주문은 전송되지 않았습니다.`;
  confirmation.hidden = false;
});
refreshQuantities();
