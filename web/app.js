const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) =>
  ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

let state = { patientId: null, encounterId: null, rx: [], formulas: [] };

function toast(msg) {
  const t = $('toast');
  t.textContent = msg;
  t.classList.add('show');
  clearTimeout(t._h);
  t._h = setTimeout(() => t.classList.remove('show'), 1800);
}

async function api(path, opts = {}) {
  const res = await fetch('/api' + path, {
    headers: { 'Content-Type': 'application/json' },
    ...opts,
  });
  const text = await res.text();
  let data = null;
  try { data = text ? JSON.parse(text) : null; } catch { data = text; }
  if (!res.ok) {
    const detail = data && data.detail ? data.detail : data;
    const err = new Error(typeof detail === 'string' ? detail : '请求失败');
    err.payload = detail;
    err.status = res.status;
    throw err;
  }
  return data;
}

/* ---------------- tabs ---------------- */
document.querySelectorAll('nav button').forEach((b) => {
  b.onclick = () => {
    document.querySelectorAll('nav button').forEach((x) => x.classList.remove('active'));
    document.querySelectorAll('.panel').forEach((x) => x.classList.remove('active'));
    b.classList.add('active');
    $('panel-' + b.dataset.tab).classList.add('active');
    if (b.dataset.tab === 'rx') loadRxEncounters();
    if (b.dataset.tab === 'knowledge') doSearch();
    if (b.dataset.tab === 'assistant') loadFormulas();
  };
});

/* ---------------- health ---------------- */
async function initHealth() {
  try {
    const h = await api('/health');
    const badge = $('llmBadge');
    if (h.llm_configured) {
      badge.textContent = 'AI 已接入';
      badge.classList.remove('off');
    } else {
      badge.textContent = 'AI 未配置 · 规则引擎';
    }
  } catch { /* 忽略 */ }
}

/* ---------------- patients ---------------- */
async function loadPatients(q = '') {
  const rows = await api('/patients' + (q ? '?q=' + encodeURIComponent(q) : ''));
  $('patientCount').textContent = rows.length ? `共 ${rows.length} 位` : '';
  const ul = $('patientList');
  if (!rows.length) {
    ul.innerHTML = '<div class="empty">暂无患者，先在下方新建</div>';
    return;
  }
  ul.innerHTML = rows.map((p) => `
    <li class="${p.id === state.patientId ? 'active' : ''}" onclick="selectPatient(${p.id})">
      <div>${esc(p.name)} <span class="meta">${esc(p.gender)}${p.birth_date ? ' · ' + esc(p.birth_date) : ''}</span></div>
      <div class="meta">${esc(p.phone || '无电话')} · #${p.id}</div>
    </li>`).join('');
}

async function createPatient() {
  const name = $('pName').value.trim();
  if (!name) return toast('请填写姓名');
  try {
    const p = await api('/patients', {
      method: 'POST',
      body: JSON.stringify({
        name,
        gender: $('pGender').value,
        phone: $('pPhone').value.trim() || null,
        birth_date: $('pBirth').value.trim() || null,
      }),
    });
    $('pName').value = ''; $('pPhone').value = ''; $('pBirth').value = '';
    toast('患者已创建');
    await loadPatients();
    selectPatient(p.id);
  } catch (e) { toast(e.message); }
}

async function selectPatient(id) {
  state.patientId = id;
  await loadPatients($('patientSearch').value.trim());
  const p = await api('/patients/' + id);
  $('currentPatient').textContent = `${p.name} · ${p.gender} · #${p.id}`;
  renderEncounters(p.encounters || []);
}

function renderEncounters(list) {
  const box = $('encounterList');
  if (!list.length) {
    box.innerHTML = '<div class="empty">该患者尚无就诊记录</div>';
    return;
  }
  box.innerHTML = list.map((e) => {
    const f = e.four_dx || {};
    const extra = [f.wang, f.qie].filter(Boolean).join(' / ');
    return `<li onclick="state.encounterId=${e.id};toast('已选就诊 #${e.id}')">
      <div>${esc(e.chief || '（未填主诉）')}</div>
      <div class="meta">${esc(e.visit_at)} ${e.syndrome ? '· ' + esc(e.syndrome) : ''}</div>
      ${extra ? `<div class="meta">${esc(extra).slice(0, 80)}</div>` : ''}
    </li>`;
  }).join('');
}

async function createEncounter() {
  if (!state.patientId) return toast('请先选择患者');
  const body = {
    chief: $('eChief').value.trim(),
    four_dx: {
      wang: $('eWang').value.trim(),
      wen: $('eWen').value.trim(),
      ask: $('eAsk').value.trim(),
      qie: $('eQie').value.trim(),
    },
    syndrome: $('eSyndrome').value.trim() || null,
    principle: $('ePrinciple').value.trim() || null,
  };
  if (!body.chief && !Object.values(body.four_dx).some(Boolean)) {
    return toast('请至少填写主诉或一项四诊信息');
  }
  try {
    const e = await api(`/patients/${state.patientId}/encounters`, {
      method: 'POST', body: JSON.stringify(body),
    });
    state.encounterId = e.id;
    ['eChief', 'eWang', 'eWen', 'eAsk', 'eQie', 'eSyndrome', 'ePrinciple']
      .forEach((k) => { $(k).value = ''; });
    toast('就诊已保存');
    selectPatient(state.patientId);
  } catch (err) { toast(err.message); }
}

$('patientSearch').addEventListener('input', (e) => loadPatients(e.target.value.trim()));

/* ---------------- 开方 ---------------- */
async function loadRxEncounters() {
  const rows = await api('/encounters?limit=20');
  const box = $('rxEncounterList');
  if (!rows.length) {
    box.innerHTML = '<div class="empty">暂无就诊记录，先去门诊录入</div>';
    return;
  }
  box.innerHTML = rows.map((e) => `
    <li class="${e.id === state.encounterId ? 'active' : ''}" onclick="pickEncounter(${e.id}, '${esc(e.patient_name)}')">
      <div>${esc(e.patient_name)} · ${esc(e.chief || '未填主诉')}</div>
      <div class="meta">${esc(e.visit_at)} · 就诊 #${e.id}${e.syndrome ? ' · ' + esc(e.syndrome) : ''}</div>
    </li>`).join('');
}

function pickEncounter(id, name) {
  state.encounterId = id;
  $('rxTarget').textContent = `就诊 #${id} · ${name}`;
  loadRxEncounters();
}

async function loadFormulas() {
  if (state.formulas.length) return renderFormulaChips();
  state.formulas = await api('/formulas');
  renderFormulaChips();
}

function renderFormulaChips() {
  $('formulaChips').innerHTML = state.formulas.map((f, i) =>
    `<button class="chip" onclick="loadFormula(${i})">${esc(f.name)}</button>`).join('');
}

function loadFormula(i) {
  const f = state.formulas[i];
  state.rx = f.composition.map((c) => ({ name: c.name, grams: c.grams }));
  $('rxNote').value = `水煎服，日一剂，早晚分服（${f.name} · ${f.source}）`;
  renderRx();
  checkRx();
  toast(`已载入 ${f.name}`);
}

function addHerb() {
  const name = $('rxHerb').value.trim();
  const grams = parseFloat($('rxGrams').value) || 0;
  if (!name) return toast('请填写药名');
  if (grams <= 0) return toast('克数需大于 0');
  state.rx.push({ name, grams });
  $('rxHerb').value = '';
  renderRx();
  checkRx();
}

function removeHerb(i) {
  state.rx.splice(i, 1);
  renderRx();
  checkRx();
}

function renderRx() {
  const body = $('rxBody');
  body.innerHTML = state.rx.map((h, i) => `
    <tr>
      <td>${esc(h.name)}</td>
      <td>${h.grams} g</td>
      <td><button class="btn ghost small" onclick="removeHerb(${i})">移除</button></td>
    </tr>`).join('');
  $('rxEmpty').style.display = state.rx.length ? 'none' : 'block';
}

let checkTimer = null;
function checkRx() {
  clearTimeout(checkTimer);
  checkTimer = setTimeout(async () => {
    const box = $('rxWarnings');
    if (!state.rx.length) { box.innerHTML = ''; return; }
    try {
      const r = await api('/prescriptions/check', {
        method: 'POST',
        body: JSON.stringify({ herbs: state.rx, pregnant: $('rxPregnant').value === 'true' }),
      });
      if (!r.warnings.length) {
        box.innerHTML = '<div class="alert ok">配伍校验通过，未发现十八反、十九畏或妊娠禁忌。</div>';
        return;
      }
      box.innerHTML = r.warnings.map((w) => `
        <div class="alert ${w.level === 'block' ? 'block' : 'warn'}">
          <span class="kind">${esc(w.kind)}</span>${esc(w.message)}
          <div style="font-size:12px;margin-top:2px">涉及：${esc(w.herbs.join('、'))}</div>
        </div>`).join('');
    } catch (e) { box.innerHTML = `<div class="alert warn">${esc(e.message)}</div>`; }
  }, 250);
}

$('rxPregnant').addEventListener('change', checkRx);
$('rxHerb').addEventListener('keydown', (e) => { if (e.key === 'Enter') addHerb(); });

async function saveRx(force) {
  if (!state.encounterId) return toast('请先选择就诊记录');
  if (!state.rx.length) return toast('处方为空');
  try {
    const r = await api('/prescriptions', {
      method: 'POST',
      body: JSON.stringify({
        encounter_id: state.encounterId,
        herbs: state.rx,
        dose_note: $('rxNote').value.trim() || null,
        pregnant: $('rxPregnant').value === 'true',
        acknowledge_warnings: !!force,
      }),
    });
    toast(`处方已保存 #${r.id}`);
    state.rx = [];
    renderRx();
    $('rxWarnings').innerHTML = '';
  } catch (e) {
    const p = e.payload;
    if (p && p.warnings) {
      $('rxWarnings').innerHTML = p.warnings.map((w) => `
        <div class="alert ${w.level === 'block' ? 'block' : 'warn'}">
          <span class="kind">${esc(w.kind)}</span>${esc(w.message)}
        </div>`).join('');
      toast('处方被拦截，请修改');
    } else {
      toast(e.message);
    }
  }
}

/* ---------------- 知识库 ---------------- */
async function doSearch() {
  const q = $('kQuery').value.trim();
  const box = $('kResult');
  box.innerHTML = '<div class="empty">检索中…</div>';
  const [k, h, f] = await Promise.all([
    api('/knowledge?q=' + encodeURIComponent(q)),
    api('/herbs?q=' + encodeURIComponent(q)),
    api('/formulas?q=' + encodeURIComponent(q)),
  ]);

  let html = '';
  if (k.items.length) {
    html += '<h2 style="font-size:13px;color:var(--ink-3);font-weight:400">古籍条文</h2>';
    html += k.items.map((it) => `
      <div class="card" style="margin-bottom:8px;padding:12px">
        <div class="kv"><b>${esc(it.title)}</b>
          <span class="meta" style="color:var(--ink-3)"> · ${esc(it.source)} · ${esc(it.category)}</span></div>
        <div style="margin-top:6px">${esc(it.content)}</div>
      </div>`).join('');
  }
  if (f.length) {
    html += '<h2 style="font-size:13px;color:var(--ink-3);font-weight:400;margin-top:14px">方剂</h2>';
    html += f.map((x) => `
      <div class="card" style="margin-bottom:8px;padding:12px">
        <div class="kv"><b>${esc(x.name)}</b>
          <span style="color:var(--ink-3)"> · ${esc(x.source || '')}</span></div>
        <div class="kv">功用：${esc(x.function || '')}</div>
        <div class="kv">主治：${esc(x.indication || '')}</div>
        <div class="kv" style="color:var(--ink-3)">组成：${x.composition.map((c) => esc(c.name) + c.grams + 'g').join('、')}</div>
      </div>`).join('');
  }
  if (h.length) {
    html += '<h2 style="font-size:13px;color:var(--ink-3);font-weight:400;margin-top:14px">中药</h2>';
    html += '<table><thead><tr><th>药名</th><th>性味</th><th>归经</th><th>功效</th></tr></thead><tbody>'
      + h.map((x) => `<tr><td>${esc(x.name)}</td><td>${esc(x.nature)}</td><td>${esc(x.meridian)}</td><td>${esc(x.effect)}</td></tr>`).join('')
      + '</tbody></table>';
  }
  box.innerHTML = html || '<div class="empty">未检索到相关内容</div>';
}

/* ---------------- AI 助手 ---------------- */
async function askAI() {
  const box = $('aiResult');
  box.innerHTML = '<div class="empty">推理中…</div>';
  const payload = {
    chief: $('aChief').value.trim(),
    age: parseInt($('aAge').value) || null,
    gender: $('aGender').value,
    four_dx: {
      wang: $('aWang').value.trim(),
      wen: $('aWen').value.trim(),
      ask: $('aAsk').value.trim(),
      qie: $('aQie').value.trim(),
    },
  };
  try {
    const r = await api('/assistant/advice', { method: 'POST', body: JSON.stringify(payload) });
    $('aiMode').textContent = r.mode === 'llm' ? '来源：大模型' : '来源：内置规则引擎';
    let html = '';
    if (r.candidates.length) {
      html += r.candidates.map((c) => `
        <div class="card" style="margin-bottom:8px;padding:12px">
          <div class="kv"><b>${esc(c.syndrome)}</b>
            <span class="badge" style="margin-left:6px">${esc(c.confidence || '')}</span></div>
          <div class="kv">依据：${esc(c.basis || '')}</div>
          ${c.principle ? `<div class="kv">治法：${esc(c.principle)}</div>` : ''}
          <div class="kv">参考方：${esc(c.formula || '')}</div>
        </div>`).join('');
    } else {
      html += '<div class="empty">未匹配到明确证型线索</div>';
    }
    html += `<div class="disclaimer">${esc(r.reasoning || '')}</div>`;
    html += `<div class="disclaimer" style="border-left-color:var(--danger);background:var(--danger-soft);color:var(--danger)">${esc(r.disclaimer)}</div>`;
    box.innerHTML = html;
  } catch (e) {
    box.innerHTML = `<div class="alert warn">${esc(e.message)}</div>`;
  }
}

/* ---------------- boot ---------------- */
initHealth();
loadPatients();
loadFormulas();
