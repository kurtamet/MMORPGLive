'use strict';
// Изометрический город. Рисуем только когда что-то изменилось.
const SPOTS = {
  market: { x: 0, y: 0, h: 2.1, wall: '#4d6b78', sign: 'ИДЕИ', neon: '#ffd23f' },
  lab: { x: 4.2, y: 0, h: 3.0, wall: '#5a5470', sign: 'ЛАБ', neon: '#35e0d0' },
  temple: { x: 8.4, y: 0, h: 4.0, wall: '#443a55', sign: 'ХРАМ', neon: '#d9c8ff' },
  bar: { x: 0, y: 4.6, h: 1.7, wall: '#7a4a4a', sign: 'БАР', neon: '#ff4d8d' },
  square: { x: 4.2, y: 4.6, h: 0.18, wall: '#6b6280', sign: 'ПЛОЩАДЬ', neon: '#6cb4f5' },
  offices: { x: 8.4, y: 4.6, h: 3.3, wall: '#50506e', sign: 'ОФИСЫ', neon: '#7ae582' },
};
const shade = (hex, k) => '#' + [1, 3, 5].map(i =>
  Math.min(255, Math.round(parseInt(hex.slice(i, i + 2), 16) * k)).toString(16).padStart(2, '0')).join('');

function drawCity(canvas, state) {
  const width = canvas.clientWidth, height = canvas.clientHeight;
  if (!width || !height) return;
  const ratio = window.devicePixelRatio || 1;
  canvas.width = width * ratio; canvas.height = height * ratio;
  const g = canvas.getContext('2d');
  g.scale(ratio, ratio);
  const u = Math.min(width / 23.8, height / 14.8);
  const P = (x, y, z = 0) => [width / 2 + (x - y - 1.5) * u * 0.94, (height - 14.5 * u) / 2 + 2.8 * u + (x + y) * u * 0.5 - z * u];
  const poly = (color, ...points) => {
    g.beginPath(); points.forEach((p, i) => g[i ? 'lineTo' : 'moveTo'](...p)); g.closePath(); g.fillStyle = color; g.fill();
  };
  const box = (x, y, w, d, h, color, z = 0) => {
    poly(shade(color, 0.72), P(x, y + d, z), P(x + w, y + d, z), P(x + w, y + d, z + h), P(x, y + d, z + h));
    poly(shade(color, 0.5), P(x + w, y, z), P(x + w, y + d, z), P(x + w, y + d, z + h), P(x + w, y, z + h));
    poly(color, P(x, y, z + h), P(x + w, y, z + h), P(x + w, y + d, z + h), P(x, y + d, z + h));
  };
  const sky = g.createLinearGradient(0, 0, 0, height);
  sky.addColorStop(0, '#4b93ea'); sky.addColorStop(1, '#8cc6f7');
  g.fillStyle = sky; g.fillRect(0, 0, width, height);

  box(-1.2, -1, 14, 10.6, 0.5, '#6d6184', -0.5);
  poly('#4b435a', P(-1.2, 3.35), P(12.8, 3.35), P(12.8, 4.35), P(-1.2, 4.35));
  for (let x = -0.8; x < 12.4; x += 1.4) poly('#ffa64d', P(x, 3.81), P(x + 0.7, 3.81), P(x + 0.7, 3.9), P(x, 3.9));

  const labels = [];
  for (const [id, s] of Object.entries(SPOTS)) {
    const w = 3, d = 1.9;
    box(s.x, s.y, w, d, s.h, s.wall);
    if (s.h > 1) {
      for (let z = 0.75; z < s.h - 0.45; z += 0.75)
        for (let i = 0; i < 4; i++) {
          const x = s.x + 0.3 + i * 0.65, lit = (i * 7 + Math.round(z * 4) + id.length) % 3;
          poly(lit ? '#ffd08a' : '#2f2840', P(x, s.y + d, z), P(x + 0.4, s.y + d, z), P(x + 0.4, s.y + d, z + 0.35), P(x, s.y + d, z + 0.35));
        }
      box(s.x + 0.3, s.y + 0.3, 0.7, 0.6, 0.4, shade(s.wall, 1.15), s.h);
      box(s.x + 1.8, s.y + 0.5, 0.5, 0.5, 0.65, shade(s.wall, 0.9), s.h);
    } else {
      box(s.x + 1.2, s.y + 0.6, 0.6, 0.6, 0.5, '#8d82a5', s.h);
      box(s.x + 1.4, s.y + 0.8, 0.2, 0.2, 1.1, '#6cb4f5', s.h + 0.5);
    }
    labels.push([s, P(s.x + w / 2, s.y + d, s.h > 1 ? s.h - 0.05 : 2.3)]);
  }
  g.textAlign = 'center'; g.textBaseline = 'middle';
  for (const [s, [x, y]] of labels) {
    g.font = `700 ${Math.max(10, u * 0.52)}px system-ui, sans-serif`;
    const half = g.measureText(s.sign).width / 2 + 6, tall = Math.max(15, u * 0.8);
    g.fillStyle = '#1d1728'; g.fillRect(x - half, y - tall / 2, half * 2, tall);
    g.strokeStyle = s.neon; g.lineWidth = 1.5; g.strokeRect(x - half, y - tall / 2, half * 2, tall);
    g.fillStyle = s.neon; g.fillText(s.sign, x, y + 0.5);
  }

  const groups = {};
  for (const c of state.chars) (groups[c.place] ||= []).push(c);
  const bubbles = [];
  for (const [place, people] of Object.entries(groups)) {
    const s = SPOTS[place];
    people.forEach((c, i) => {
      const x = s.x + 0.2 + (i % 5) * 0.68, y = s.y + 2.2 + Math.floor(i / 5) * 0.55;
      box(x, y, 0.3, 0.3, 0.62, c.color);
      box(x + 0.04, y + 0.04, 0.22, 0.22, 0.22, '#f2d9c4', 0.66);
      const [px, py] = P(x + 0.15, y + 0.15, 1.1);
      if (state.now === c.id) {
        g.fillStyle = '#ffb35c'; g.beginPath(); g.moveTo(px, py); g.lineTo(px - 5, py - 9); g.lineTo(px + 5, py - 9); g.fill();
      }
      if (c.last_say && state.tick - c.last_say_tick <= 1) bubbles.push([c, px, py - 12]);
    });
  }
  g.font = '12px system-ui, sans-serif'; g.textAlign = 'left';
  const placed = [];
  for (const [c, px, py] of bubbles.slice(0, 5)) {
    let text = `${c.name}: ${c.last_say}`;
    const max = Math.min(230, width * 0.55);
    if (g.measureText(text).width > max) {
      while (g.measureText(text + '…').width > max) text = text.slice(0, -1);
      text += '…';
    }
    const w = g.measureText(text).width + 14, h = 22;
    const x = Math.max(4, Math.min(width - w - 4, px - w / 2));
    let y = Math.max(4, py - h);
    while (placed.some(b => x < b.x + b.w && x + w > b.x && y < b.y + h + 2 && y + h + 2 > b.y) && y > 4) y -= 4;
    placed.push({ x, y, w });
    g.fillStyle = '#f1ebf7'; g.fillRect(x, y, w, h);
    g.fillStyle = '#2a2433'; g.fillText(text, x + 7, y + h / 2 + 0.5);
  }
}
