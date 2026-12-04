// Multi-Condition Tracker & Saved History

  // ------------------ 다중 질환 트래커 고도화 (Requirement #6) ------------------
  function updateCofactorBanner() {
    const activeList = [];
    if (document.getElementById('cofCold').checked) activeList.push('감기/발열');
    if (document.getElementById('cofPeriod').checked) activeList.push('생리 주기');
    if (document.getElementById('cofNsaids').checked) activeList.push('NSAIDs 복용');
    const fatigue = parseInt(document.getElementById('fatigueSlider').value, 10);
    if (fatigue >= 4) activeList.push(`고피로(${fatigue}단계)`);

    const hasBuffer = document.getElementById('cofCold').checked ||
                      document.getElementById('cofPeriod').checked ||
                      document.getElementById('cofNsaids').checked ||
                      fatigue >= 4;

    const banner = document.getElementById('cofactorSummaryBanner');
    const pill = document.getElementById('cofactorBufferPill');
    if (activeList.length > 0) {
      banner.style.background = '#fffbeb';
      banner.style.borderColor = '#fde68a';
      banner.style.color = '#92400e';
      banner.firstElementChild.innerHTML = `<strong>면역 임계값 주의:</strong> 활성 보조인자 (${activeList.join(', ')})`;
      pill.className = 'pill pill-warning';
      pill.innerText = hasBuffer ? '타이머 가산 +0.5h 적용' : '피로 누적 주의';
    } else {
      banner.style.background = '#f0fdf4';
      banner.style.borderColor = '#bbf7d0';
      banner.style.color = '#065f46';
      banner.firstElementChild.innerHTML = '<strong>면역 임계값 상태:</strong> 안정 (추가 가산 시간 없음)';
      pill.className = 'pill pill-safe';
      pill.innerText = '타이머 가산 +0.0h';
    }
  }

  function setCondition(type, value, el) {
    const parent = el.parentElement;
    parent.querySelectorAll('.btn-toggle').forEach(b => b.classList.remove('active', 'active-danger'));
    if (value === 'ACUTE' || value === 'CRITICAL') el.classList.add('active-danger');
    else el.classList.add('active');

    const navCondBadge = document.getElementById('navConditionBadge');
    if (type === 'ana') {
      currentAnaStatus = value;
      const b = document.getElementById('statusAnaBadge');
      if (value === 'NORMAL') { b.innerText = '정상/안정'; b.style.color = 'var(--safe)'; navCondBadge.className = 'nav-badge'; navCondBadge.innerText = '안정'; }
      else if (value === 'WARNING') { b.innerText = '가려움 전조'; b.style.color = 'var(--warning)'; navCondBadge.className = 'nav-badge badge-warning'; navCondBadge.innerText = '전조'; }
      else if (value === 'ACUTE') { b.innerText = '급성 발작'; b.style.color = 'var(--danger)'; navCondBadge.className = 'nav-badge badge-danger'; navCondBadge.innerText = '발작'; }
      else { b.innerText = '이상성 관찰기'; b.style.color = 'var(--primary)'; navCondBadge.className = 'nav-badge'; navCondBadge.innerText = '관찰'; }
    } else if (type === 'asthma') {
      currentAsthmaStatus = value;
      const b = document.getElementById('statusAsthmaBadge');
      if (value === 'NORMAL') { b.innerText = '정상/안정'; b.style.color = 'var(--safe)'; }
      else if (value === 'CRITICAL') { b.innerText = '호흡곤란 위험'; b.style.color = 'var(--danger)'; navCondBadge.className = 'nav-badge badge-danger'; navCondBadge.innerText = '호흡곤란'; }
      else { b.innerText = STATUS_LABELS[value] || value; b.style.color = 'var(--warning)'; }
    }
  }

  function syncCofactors() {
    updateCofactorBanner();
    calcTimer();
    syncPlannerCofactorFromTracker();
  }

  function loadLatestConditionStatus() {
    fetch('/api/status')
      .then(r => r.json())
      .then(s => {
        if (!s) return;
        const anaBtn = document.querySelector(`#groupAna .btn-toggle[data-val="${s.anaphylaxis_status}"]`);
        if (anaBtn) setCondition('ana', s.anaphylaxis_status, anaBtn);
        const asthmaBtn = document.querySelector(`#groupAsthma .btn-toggle[data-val="${s.asthma_status}"]`);
        if (asthmaBtn) setCondition('asthma', s.asthma_status, asthmaBtn);

        document.getElementById('cofCold').checked = !!s.cold_flu_active;
        document.getElementById('cofPeriod').checked = !!s.menstruation_active;
        document.getElementById('cofNsaids').checked = !!s.nsaids_taken;
        const fat = s.fatigue_level || 1;
        document.getElementById('fatigueSlider').value = fat;
        document.getElementById('fatigueVal').innerText = fat + '단계';
        if (s.notes) document.getElementById('condNotesInput').value = s.notes;
        if (s.recorded_at) {
          document.getElementById('lastConditionSavedAt').innerText = '최근 기록: ' + String(s.recorded_at).slice(0, 16).replace('T', ' ');
        }
        syncCofactors();
      }).catch(() => {});
  }

  function saveStatusToDb() {
    const payload = {
      anaphylaxis_status: currentAnaStatus,
      asthma_status: currentAsthmaStatus,
      cold_flu_active: document.getElementById('cofCold').checked,
      menstruation_active: document.getElementById('cofPeriod').checked,
      fatigue_level: parseInt(document.getElementById('fatigueSlider').value, 10),
      nsaids_taken: document.getElementById('cofNsaids').checked,
      notes: document.getElementById('condNotesInput').value.trim()
    };

    fetch('/api/status', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload)
    }).then(r => r.json()).then(res => {
      if (res.status === 'success') {
        document.getElementById('lastConditionSavedAt').innerText = '최근 기록: ' + String(res.recorded_at).slice(0, 16).replace('T', ' ');
        document.getElementById('condNotesInput').value = '';
        loadConditionHistory();
        loadTimerHistory();
        loadMealAnalytics();
        calcTimer();
        alert('현재 컨디션 상태가 저장되었으며 활성 타이머에도 반영되었습니다.');
      } else {
        alert('저장 실패: ' + (res.error || '오류'));
      }
    }).catch(err => alert('저장 오류: ' + err));
  }

  let cachedConditionLogs = [];
  const condHistoryPageState = { page: 1, pageSize: 10 };

  function loadConditionHistory() {
    fetch('/api/status/history?limit=500')
      .then(r => r.json())
      .then(logs => {
        cachedConditionLogs = logs || [];
        document.getElementById('condHistoryCount').innerText = cachedConditionLogs.length;
        document.getElementById('condStatTotal').innerText = `${cachedConditionLogs.length}회`;
        const alertCnt = cachedConditionLogs.filter(l => l.anaphylaxis_status !== 'NORMAL' || l.asthma_status !== 'NORMAL').length;
        document.getElementById('condStatAlert').innerText = `${alertCnt}회`;
        const avgFat = cachedConditionLogs.length ? (cachedConditionLogs.reduce((acc, l) => acc + (l.fatigue_level || 1), 0) / cachedConditionLogs.length).toFixed(1) : '0.0';
        document.getElementById('condStatFatigue').innerText = `${avgFat} / 5`;
        renderConditionHistoryTable();
      }).catch(() => {});
  }

  function renderConditionHistoryTable() {
    const tbody = document.getElementById('condHistoryTableBody');
    if (!cachedConditionLogs.length) {
      tbody.innerHTML = '<tr><td colspan="7" style="text-align: center; color: var(--text-muted);">저장된 컨디션 기록이 없습니다.</td></tr>';
      renderPaginationBar('condHistoryPagination', condHistoryPageState, 0, renderConditionHistoryTable);
      return;
    }
    const { slice, total } = paginateList(cachedConditionLogs, condHistoryPageState);
    tbody.innerHTML = slice.map(l => {
      const dt = String(l.recorded_at || '').slice(0, 16).replace('T', ' ');
      const anaCls = l.anaphylaxis_status === 'NORMAL' ? 'pill-safe' : (l.anaphylaxis_status === 'ACUTE' ? 'pill-danger' : 'pill-warning');
      const astCls = l.asthma_status === 'NORMAL' ? 'pill-safe' : (l.asthma_status === 'CRITICAL' ? 'pill-danger' : 'pill-warning');
      const cofs = [];
      if (l.cold_flu_active) cofs.push('감기');
      if (l.menstruation_active) cofs.push('생리');
      if (l.nsaids_taken) cofs.push('NSAIDs');
      return `
        <tr>
          <td data-label="기록 일시" style="white-space:nowrap;">${escapeHtml(dt)}</td>
          <td data-label="아나필락시스"><span class="pill ${anaCls}">${escapeHtml(STATUS_LABELS[l.anaphylaxis_status] || l.anaphylaxis_status)}</span></td>
          <td data-label="천식"><span class="pill ${astCls}">${escapeHtml(STATUS_LABELS[l.asthma_status] || l.asthma_status)}</span></td>
          <td data-label="보조 인자">${cofs.length ? cofs.map(c => `<span class="pill pill-warning" style="margin-right:3px;">${c}</span>`).join('') : '<span style="color:var(--text-muted);">없음</span>'}</td>
          <td data-label="피로도" style="white-space:nowrap;">${l.fatigue_level}단계</td>
          <td data-label="메모">${escapeHtml(l.notes || '-')}</td>
          <td data-label="관리" class="td-actions"><button class="btn-sm-del" onclick="deleteConditionLog(${l.id})">삭제</button></td>
        </tr>
      `;
    }).join('');
    renderPaginationBar('condHistoryPagination', condHistoryPageState, total, renderConditionHistoryTable, [10, 20, 50]);
  }

  function deleteConditionLog(id) {
    if (!confirm('이 컨디션 기록을 삭제하시겠습니까?')) return;
    fetch('/api/status/delete', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ id: id })
    }).then(() => loadConditionHistory()).catch(() => {});
  }

