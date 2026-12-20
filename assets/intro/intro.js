const nav = document.getElementById('main-nav');
const toggle = document.querySelector('.toggle');
const compact = window.matchMedia('(max-width:950px)');
function orderHeader() {
  const languages = document.querySelector('.languages');
  if (compact.matches) toggle.before(languages);
  else nav.after(languages);
  menu(false);
}
compact.addEventListener('change', orderHeader);
orderHeader();
function menu(open) {
  nav.classList.toggle('visible', open);
  toggle.setAttribute('aria-expanded', String(open));
}
toggle.addEventListener('click', () => menu(!nav.classList.contains('visible')));
document.addEventListener('keydown', event => {
  if (event.key === 'Escape' && nav.classList.contains('visible')) {
    menu(false);
    toggle.focus();
  }
});
document.addEventListener('focusin', event => {
  if (event.target !== toggle && !nav.contains(event.target)) menu(false);
});
document.addEventListener('click', event => {
  if (!event.target.closest('header')) menu(false);
});
const shorter=document.querySelector('#days-30 .bars');
const tail=[...document.querySelectorAll('#days-90 .bars i')].slice(-30);
shorter.replaceChildren(...tail.map(bar=>bar.cloneNode()));
const switches = document.querySelectorAll('.switch button');
switches.forEach(button => button.addEventListener('click', () => {
  switches.forEach(b => {
    const selected = b === button;
    document.getElementById(b.getAttribute('aria-controls')).hidden = !selected;
    b.setAttribute('aria-pressed', String(selected));
    if (selected) {
      const figure=document.getElementById(b.getAttribute('aria-controls'));
      document.getElementById('period-readout').textContent=figure.querySelector('.sr').textContent;
    }
  });
}));
document.querySelectorAll('.plot').forEach(plot => {
  const input = plot.querySelector('input');
  const tip = plot.querySelector('.tooltip');
  const bars = plot.querySelectorAll('i');
  let current = null;
  let dismiss;
  function later() {
    clearTimeout(dismiss);
    dismiss = setTimeout(clear, 3200);
  }
  function inspect(index) {
    clearTimeout(dismiss);
    if (bars[index] === current && !tip.hidden) return;
    if (current) current.classList.remove('active');
    current = bars[index];
    current.classList.add('active');
    input.value = index;
    input.setAttribute('aria-valuetext', current.dataset.label);
    tip.textContent = current.dataset.label;
    tip.hidden = false;
    const left = current.offsetLeft + (current.offsetWidth - tip.offsetWidth) / 2;
    tip.style.left = Math.max(0, Math.min(left, plot.clientWidth - tip.offsetWidth)) + 'px';
    tip.style.top = Math.max(-14, current.offsetTop - tip.offsetHeight - 6) + 'px';
  }
  function clear() {
    if (current) current.classList.remove('active');
    clearTimeout(dismiss);
    tip.hidden = true;
  }
  function pointer(e) {
    const x = (e.clientX - input.getBoundingClientRect().left) / input.clientWidth;
    inspect(Math.min(bars.length - 1, Math.max(0, Math.floor(x * bars.length))));
  }
  input.addEventListener('pointermove', pointer);
  input.addEventListener('pointerdown', pointer);
  input.addEventListener('pointerleave', e => {
    if (e.pointerType === 'mouse') clear();
    else later();
  });
  input.addEventListener('pointerup', e => {
    if (e.pointerType !== 'mouse') later();
  });
  input.addEventListener('pointercancel', clear);
  window.addEventListener('scroll', clear, {passive:true});
  input.addEventListener('input', () => inspect(input.valueAsNumber));
  input.addEventListener('focus', () => inspect(input.valueAsNumber));
  input.addEventListener('blur', clear);
  document.addEventListener('keydown', event => { if (event.key === 'Escape') clear(); });
  document.querySelectorAll('.switch button').forEach(b=>b.addEventListener('click',clear));
  window.addEventListener('resize', clear);
  document.addEventListener('pointerdown', e => { if (e.target !== input) clear(); });
});
