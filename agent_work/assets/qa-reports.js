(() => {
  const query = new URLSearchParams(location.search);
  const $ = (id) => document.getElementById(id);
  if (!$('qa-manual').hidden) return;
  const section = query.get('qa') === 'cases' ? 'cases' : 'runs';
  const escape = (value) => `${value ?? ''}`.replace(/[&<>"']/g, (character) =>
    ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'})[character]);
  const kinds = {api: 'API 직접 검증', browser: '브라우저 UI', visual: '디자인 비교', manual: '수동 확인'};
  const modes = {mock: 'Mock', real: '실데이터', manual: '수동'};
  const statuses = {
    passed: '통과', failed: '실패', flaky: '재시도 후 통과', blocked: '차단',
    skipped: '건너뜀', not_selected: '미선택', not_run: '미실행', review_pending: '검토 대기',
  };
  const evidenceKinds = {screenshot: '스크린샷', trace: '트레이스', figma: 'Figma', finding: '비교 결과', reference: '참조'};
  const body = $('qa-report-body');
  const editor = $('case-editor');
  const form = $('case-form');
  const caseId = query.get('case') || '';
  const runId = query.get('run') || '';
  const ticketId = query.get('ticket') || '';
  const search = query.get('q') || '';
  const report = query.get('report') === 'detail' ? 'detail' : 'summary';
  const offset = /^\d+$/.test(query.get('offset') || '') ? Number(query.get('offset')) : 0;
  const channelFilters = {kind: query.get('kind') || '', mode: query.get('mode') || ''};
  const resultFilters = {area: query.get('area') || '', status: query.get('status') || ''};
  const url = (path, fields = {}) => {
    const params = new URLSearchParams(Object.entries(fields).filter(([, value]) => value !== '' && value != null)).toString();
    const target = params ? `${path}?${params}` : path;
    return window.workUrl ? window.workUrl(target) : target;
  };
  const casesUrl = (fields) => url('/qa', {qa: 'cases', ...fields});
  const runsUrl = (fields) => url('/qa', {qa: 'runs', ...fields});
  const reportFilters = (view) => view === 'detail' ? {...channelFilters, ...resultFilters} : channelFilters;
  const reportUrl = (view, fields) => runsUrl({run: runId, report: view, case: caseId, ...reportFilters(view), ...fields});
  const link = (href, text, className = 'source-link') => `<a class="${className}" href="${escape(href)}">${escape(text)}</a>`;
  const muted = (text) => `<p class="muted">${escape(text)}</p>`;
  const prose = (label, text) => text ? `<div><h4>${label}</h4><p class="prose">${escape(text)}</p></div>` : '';
  const verdict = (status) => `<span class="qa-verdict" data-verdict="${escape(status)}">${escape(statuses[status] || status)}</span>`;
  const verification = (result) => `${kinds[result.kind] || result.kind} · ${modes[result.mode] || result.mode}`;
  const date = (value) => value && !Number.isNaN(Date.parse(value))
    ? new Intl.DateTimeFormat('ko-KR', {dateStyle: 'medium', timeStyle: 'short'}).format(new Date(value)) : '시각 미기록';

  async function request(path, options = {}) {
    const response = await fetch(path, options);
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || `요청에 실패했습니다. (${response.status})`);
    return data;
  }

  function pager(data, to, total = data.total) {
    const start = data.offset ?? offset;
    const size = data.limit ?? 25;
    if (!total || (start === 0 && total <= size)) return '';
    return `<nav class="qa-report-tools" aria-label="결과 페이지">
      ${start > 0 ? link(to(Math.max(0, start - size)), '이전') : ''}
      <span>${Math.min(start + 1, total)}–${Math.min(start + size, total)} / ${total}건</span>
      ${start + size < total ? link(to(start + size), '다음') : ''}
    </nav>`;
  }

  function latestResults(item) {
    const results = item.latestResults || [];
    if (!results.length) return muted('수집된 실행 결과가 없습니다.');
    return `<ul class="qa-report-rows">${results.map(result => `<li>
      <div><strong>${escape(verification(result))}</strong> ${verdict(result.status)}
        <p class="muted">${escape([result.target, result.environment, date(result.startedAt)].filter(Boolean).join(' · '))}</p>
        ${result.reason ? muted(result.reason) : ''}
      </div>${link(runsUrl({run: result.runId, report: 'detail', case: item.caseId}), '실행 상세')}
    </li>`).join('')}</ul>`;
  }

  function catalog(items) {
    return items.length ? `<ul class="qa-report-rows">${items.map(item => `<li>
      <div>${link(casesUrl({case: item.caseId, ticket: ticketId}), item.title, 'qa-row-link')}
        <p class="muted">${escape(item.caseId)} · ${escape(item.source === 'manual' ? '수동' : item.source)} · 버전 ${escape(item.version)}</p>
      </div>
      <div class="qa-case-verdicts">${(item.latestResults || []).map(result =>
        `<span title="${escape([result.target, result.environment].filter(Boolean).join(' · '))}">${escape(verification(result))} ${verdict(result.status)}</span>`).join('')}</div>
    </li>`).join('')}</ul>` : muted('조건에 맞는 케이스가 없습니다.');
  }

  let currentCase;
  async function renderCases() {
    const data = await request(url('/api/qa/cases', {case: caseId, ticket: ticketId, q: search, offset}));
    if (caseId) {
      const item = data.cases[0];
      currentCase = item;
      return `<div class="qa-report-tools">${link(casesUrl({ticket: ticketId}), '← 케이스 목록')}</div>
        ${item ? `<article class="qa-report-card">
          <header class="qa-report-card-heading"><div><p class="muted"><code>${escape(item.caseId)}</code> · 버전 ${escape(item.version)}</p>
            <h2>${escape(item.title)}</h2></div>
            ${item.source === 'manual' ? '<button class="button secondary" id="edit-case">케이스 수정</button>' : ''}
          </header>
          <dl class="qa-report-facts"><div><dt>출처</dt><dd>${escape(item.source === 'manual' ? '수동' : item.source)}</dd></div>
            ${item.pagePath ? `<div><dt>페이지 경로</dt><dd><code>${escape(item.pagePath)}</code></dd></div>` : ''}
            ${item.ticketIds?.length ? `<div><dt>관련 티켓</dt><dd>${item.ticketIds.map(id => link(url('/', {ticket: id}), id)).join(' ')}</dd></div>` : ''}
          </dl>
          ${prose('기대 결과', item.expected)}
          <section class="qa-report-section"><h3>최근 결과</h3>${latestResults(item)}</section>
        </article>` : muted('케이스를 찾을 수 없습니다.')}`;
    }
    return `<form class="qa-report-tools" id="case-search-form">
        <label for="case-search">케이스 검색</label><input type="search" id="case-search" value="${escape(search)}" placeholder="ID·제목" autocomplete="off">
        <button class="button secondary">검색</button>
        ${ticketId ? `<span>티켓 ${escape(ticketId)}</span>${link(casesUrl(), '티켓 필터 해제')}` : ''}
      </form>
      <section class="qa-report-card" aria-label="케이스 목록">${muted(`${data.total}건`)}${catalog(data.cases)}
      ${pager(data, next => casesUrl({ticket: ticketId, q: search, offset: next}))}</section>`;
  }

  function evidenceList(evidence = []) {
    if (!evidence.length) return '';
    return `<ul class="qa-evidence">${evidence.map(item => {
      const identity = `${evidenceKinds[item.kind] || item.kind} · ${item.label}`;
      const ref = item.ref || '';
      const artifact = item.kind === 'screenshot' && /^\/api\/qa\/evidence\/[a-f0-9]{64}$/.test(item.url || '');
      const figma = item.kind === 'figma' && /^https:\/\/(?:www\.)?figma\.com\/(?:design|file|proto|board)\/[A-Za-z0-9]+(?:\/[^?#]*)?(?:\?node-id=(?:[\d:-]|%3[aA])+)?$/.test(ref);
      if (artifact) {
        const href = escape(url(item.url));
        return `<li><details><summary>${escape(identity)}</summary><a href="${href}" target="_blank" rel="noopener noreferrer">
          <img src="${href}" alt="${escape(item.label)}" loading="lazy"></a>
          ${ref ? `<code>${escape(ref)}</code>` : ''}</details></li>`;
      }
      if (figma) return `<li><a class="source-link" href="${escape(ref)}" target="_blank" rel="noopener noreferrer">${escape(identity)} ↗</a></li>`;
      return `<li>${escape(identity)}${ref ? ` <code>${escape(ref)}</code>` : ''}</li>`;
    }).join('')}</ul>`;
  }

  function reportField(label, value) {
    return value ? `<div><dt>${label}</dt><dd>${escape(value)}</dd></div>` : '';
  }

  function resultHeading(result, title, actions = '') {
    const caseReference = report === 'detail' ? link(casesUrl({case: result.caseId}), result.caseId, 'qa-result-case') : escape(result.caseId);
    return `<header class="qa-result-heading">
      <div><h3>${escape(title || result.caseId)}</h3>
        <p class="qa-result-meta"><code>${caseReference}</code> · v${escape(result.caseVersion)} ·
          ${escape([result.area, verification(result), result.target].filter(Boolean).join(' · '))}</p>
      </div><div class="qa-result-controls">${verdict(result.status)}${actions}</div>
    </header>`;
  }

  function renderResult(result) {
    const snapshot = result.case;
    const attempts = result.attempts || [];
    return `<li class="qa-run-result">${resultHeading(result, snapshot?.title)}
      <dl class="qa-result-fields">
        ${reportField('실행 당시 기대 결과', snapshot?.expected || '미기록')}
        ${reportField('실제 결과', result.actual || '미기록')}
        ${reportField('사유', result.reason)}
        ${reportField('실패 지점', result.failurePoint)}
      </dl>
      <div class="qa-result-disclosures">
        ${result.evidence?.length ? `<details class="qa-evidence-panel"><summary>근거 ${result.evidence.length}건</summary>${evidenceList(result.evidence)}</details>` : ''}
        ${attempts.length ? `<details class="qa-evidence-panel"><summary>시도 기록 ${attempts.length}건</summary><ol class="qa-attempts">${attempts.map(attempt =>
          `<li><strong>${attempt.retry === 0 ? '첫 시도' : `재시도 ${escape(attempt.retry)}`}</strong> ${verdict(attempt.status)}
            ${Number.isFinite(attempt.durationMs) ? `<span class="muted">${escape(attempt.durationMs)} ms</span>` : ''}
            <dl class="qa-result-fields">${reportField('사유', attempt.reason)}${reportField('실패 지점', attempt.failurePoint)}</dl>
            ${evidenceList(attempt.evidence)}
          </li>`).join('')}</ol></details>` : ''}
      </div>
    </li>`;
  }

  function areaGrid(groups) {
    const options = (key, labels) => ['',
      ...new Set([...groups.map(group => group[key]), channelFilters[key]].filter(Boolean)),
    ].map(value => `<option value="${escape(value)}"${value === channelFilters[key] ? ' selected' : ''}>
      ${escape(value ? labels[value] || value : '전체')}</option>`).join('');
    const filtered = groups.filter(group => Object.entries(channelFilters).every(([key, value]) => !value || group[key] === value));
    const showChannels = new Set(filtered.map(verification)).size > 1;
    const areas = new Map();
    for (const group of filtered) {
      const area = group.area || '미분류';
      if (!areas.has(area)) areas.set(area, []);
      areas.get(area).push(group);
    }
    const columns = Object.entries(statuses);
    const rows = Array.from(areas, ([area, channels]) => `<tr><th scope="row">${escape(area)}</th>
      ${columns.map(([status, label]) => {
        const matches = channels.filter(channel => channel.counts[status] > 0);
        const count = matches.reduce((sum, channel) => sum + channel.counts[status], 0);
        const href = reportUrl('detail', {area, status});
        const breakdown = showChannels ? matches.map(channel =>
          `<span>${escape(verification(channel))} ${channel.counts[status]}</span>`).join('') : '';
        return `<td data-result-status="${status}">${count ?
          `<a class="qa-area-count" href="${escape(href)}" aria-label="${escape(`${area} · ${label} ${count}건`)}">${count}</a>${breakdown ? `<small class="qa-area-breakdown">${breakdown}</small>` : ''}`
          : '<span class="qa-area-zero" aria-label="0건">—</span>'}</td>`;
      }).join('')}</tr>`).join('');
    return `<section class="qa-run-overview" aria-labelledby="qa-group-title">
      <header class="qa-grid-header"><h2 id="qa-group-title">영역별 검증 결과</h2>
        <form id="qa-channel-filters" class="qa-channel-filters">
          <label>검증 종류<select name="kind">${options('kind', kinds)}</select></label>
          <label>데이터 모드<select name="mode">${options('mode', modes)}</select></label>
          <button class="button secondary">적용</button>
        </form>
      </header>
      ${rows ? `<div class="qa-area-scroll" tabindex="0" role="region" aria-label="영역별 판정 그리드">
        <table class="qa-area-grid" aria-labelledby="qa-group-title">
          <thead><tr><th scope="col">업무 영역</th>${columns.map(([, label]) => `<th scope="col">${label}</th>`).join('')}</tr></thead>
          <tbody>${rows}</tbody>
        </table></div>` : muted('해당하는 영역별 실행 결과가 없습니다.')}
    </section>`;
  }

  function activeFilters() {
    const {kind, mode, area, status} = reportFilters('detail');
    const labels = [area, status && (statuses[status] || status), kind && (kinds[kind] || kind), mode && (modes[mode] || mode)];
    const applied = labels.filter(Boolean);
    return applied.length ? `<p class="qa-result-meta qa-active-filters"><strong>필터</strong> ${escape(applied.join(' · '))}
      ${link(reportUrl('detail', {area: '', status: '', kind: '', mode: ''}), '결과 필터 해제', 'qa-result-link')}</p>` : '';
  }

  async function renderRuns() {
    if (!runId) {
      const data = await request(url('/api/qa/runs', {offset}));
      const rows = data.runs.map(run => `<li><div>
        ${link(runsUrl({run: run.runId}), run.suite || run.runId, 'qa-row-link')}
        <p class="muted">${escape([run.environment, run.source, date(run.startedAt)].filter(Boolean).join(' · '))}</p>
        <code>${escape(run.runId)}</code>
      </div>${link(runsUrl({run: run.runId}), '간략 보고서')}</li>`).join('');
      return `<section class="qa-report-card" aria-label="실행 목록">${rows ? `<ul class="qa-report-rows">${rows}</ul>` : muted('수집된 실행 결과가 없습니다.')}
        ${pager(data, next => runsUrl({offset: next}))}</section>`;
    }

    const requestFields = {run: runId, view: report, case: caseId, offset, ...reportFilters(report)};
    const data = await request(url('/api/qa/report', requestFields));
    const {run, actions, results, areaGroups = []} = data;
    const isDetail = report === 'detail';
    const total = isDetail ? data.total ?? results?.length ?? 0 : data.actionTotal ?? actions.length;
    const rows = isDetail ? results?.map(renderResult).join('') : actions.map(result => `
      <li class="qa-run-result">
        ${resultHeading(result, result.title, link(reportUrl('detail', {case: result.caseId, area: '', status: ''}), '결과 상세', 'qa-result-link'))}
        ${result.reason ? `<dl class="qa-result-fields">${reportField('사유', result.reason)}</dl>` : ''}
      </li>`).join('');
    return `<article class="qa-report-document" aria-labelledby="qa-run-title">
      <nav class="qa-report-toolbar" aria-label="실행 보고서 보기">
        ${link(runsUrl(), '← 실행 목록', 'qa-result-link')}
        <a class="qa-result-link" aria-current="${isDetail ? 'false' : 'page'}" href="${escape(reportUrl('summary'))}">간략</a>
        <a class="qa-result-link" aria-current="${isDetail ? 'page' : 'false'}" href="${escape(reportUrl('detail'))}">상세</a>
        ${link(url('/api/qa/report', requestFields), 'JSON 보기', 'qa-result-link')}
      </nav>
      <header class="qa-run-header">
        <h1 id="qa-run-title">${escape(run.suite || run.runId)}</h1>
        <dl class="qa-run-meta">
          <div><dt>실행 ID</dt><dd><code>${escape(run.runId)}</code></dd></div>
          <div><dt>환경</dt><dd>${escape(run.environment)}</dd></div>
          <div><dt>출처</dt><dd>${escape(run.source)}</dd></div>
          <div><dt>실행 시각</dt><dd>${escape(date(run.startedAt))} → ${escape(date(run.endedAt))}</dd></div>
        </dl>
        <details class="qa-run-hashes">
          <summary>검증 해시</summary>
          <dl class="qa-result-fields">${reportField('코드 SHA', run.codeSha || '미기록')}${reportField('원본 해시', run.sourceHash)}</dl>
        </details>
        ${caseId ? `<p class="qa-result-meta">케이스 <code>${escape(caseId)}</code> ${link(reportUrl(report, {case: ''}), '필터 해제', 'qa-result-link')}</p>` : ''}
      </header>
      ${isDetail ? activeFilters() : areaGrid(areaGroups)}
      <section class="qa-run-results">
        <h2>${isDetail ? '케이스별 실행 결과' : '조치할 항목'} <span class="muted">${total}건</span></h2>
        ${rows ? `<ol class="qa-report-items" start="${(data.offset ?? offset) + 1}">${rows}</ol>` : muted(isDetail ? '해당하는 결과가 없습니다.' : '조치할 항목이 없습니다.')}
        ${pager(data, next => reportUrl(report, {offset: next}), total)}
      </section>
    </article>`;
  }

  function openEditor(item) {
    form.reset();
    $('case-form-error').hidden = true;
    $('case-editor-title').textContent = item ? '수동 케이스 수정' : '수동 케이스 추가';
    const {elements} = form;
    for (const name of ['caseId', 'title', 'expected', 'pagePath']) elements.namedItem(name).value = item?.[name] || '';
    elements.namedItem('caseId').readOnly = Boolean(item);
    elements.namedItem('ticketIds').value = item?.ticketIds?.join(', ') || ticketId;
    editor.dataset.version = item?.version || '';
    editor.showModal();
    elements.namedItem(item ? 'title' : 'caseId').focus();
  }

  async function saveCase(event) {
    event.preventDefault();
    const save = $('save-case');
    const errorBox = $('case-form-error');
    if (save.disabled) return;
    const payload = Object.fromEntries(new FormData(form));
    payload.ticketIds = [...new Set(payload.ticketIds.split(',').map(id => id.trim()).filter(Boolean))];
    if (editor.dataset.version) payload.version = editor.dataset.version;
    save.disabled = true;
    errorBox.hidden = true;
    try {
      const options = {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(payload)};
      const {case: saved} = await request(url('/api/qa/cases'), options);
      editor.close();
      const destination = casesUrl({case: saved.caseId});
      if (caseId === saved.caseId && !ticketId) await render();
      else location.assign(destination);
    } catch (error) {
      errorBox.textContent = error.message;
      errorBox.hidden = false;
    } finally {
      save.disabled = false;
    }
  }

  async function render() {
    $('saved-at').textContent = '기록을 불러오는 중';
    body.setAttribute('aria-busy', 'true');
    try {
      body.innerHTML = await (section === 'cases' ? renderCases() : renderRuns());
      $('saved-at').textContent = 'SQLite 기록';
    } catch (error) {
      $('saved-at').textContent = '불러오기 실패';
      body.innerHTML = `<p class="banner error" role="alert">${escape(error.message)}</p>
        <button type="button" class="button secondary" id="retry-qa-report">다시 불러오기</button>`;
    } finally {
      body.removeAttribute('aria-busy');
    }
  }

  document.querySelector(`[data-qa-section="${section}"]`).setAttribute('aria-current', 'page');
  $('qa-reports').hidden = false;
  $('qa-report-title').textContent = section === 'cases' ? 'QA 케이스' : 'QA 실행 보고서';
  $('qa-report-description').textContent = section === 'cases' ? '기대 결과, 관련 티켓, 최근 검증 결과를 확인합니다.' : '검증 종류와 데이터 모드별로 수집한 결과를 확인합니다.';
  $('add-case').hidden = section !== 'cases';
  $('add-case').addEventListener('click', () => openEditor());
  body.addEventListener('click', event => {
    if (event.target.closest('#edit-case') && currentCase?.source === 'manual') openEditor(currentCase);
    if (event.target.closest('#retry-qa-report')) render();
  });
  body.addEventListener('submit', event => {
    if (event.target.id === 'case-search-form') {
      event.preventDefault();
      location.assign(casesUrl({ticket: ticketId, q: $('case-search').value.trim()}));
    } else if (event.target.id === 'qa-channel-filters') {
      event.preventDefault();
      const filters = Object.fromEntries(new FormData(event.target));
      location.assign(reportUrl('summary', filters));
    }
  });
  editor.addEventListener('click', event => {
    if (event.target.closest('[data-close-case]') && !$('save-case').disabled) editor.close();
  });
  editor.addEventListener('cancel', event => {
    if ($('save-case').disabled) event.preventDefault();
  });
  form.addEventListener('submit', saveCase);
  render();
})();
