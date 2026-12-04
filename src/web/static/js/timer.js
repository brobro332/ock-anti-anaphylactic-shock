// Post-Meal Safety Timer, Target Completion Time & Inline Meal Editing

  // ------------------ 타이머 지속성 및 목표 시간 계산 ------------------
  function formatTargetDateTime(targetDate, nowDate) {
    const isTomorrow = targetDate.getDate() !== nowDate.getDate();
    const h = String(targetDate.getHours()).padStart(2, '0');
    const m = String(targetDate.getMinutes()).padStart(2, '0');
    return (isTomorrow ? '익일 ' : '오늘 ') + `${h}:${m}`;
  }

  function initTimerState() {
    const savedMeal = localStorage.getItem('sentinel_meal_time');
    const savedSafe = localStorage.getItem('sentinel_safe_hours');
    const savedType = localStorage.getItem('sentinel_meal_type');
    const savedDesc = localStorage.getItem('sentinel_meal_desc');
    const savedWheat = localStorage.getItem('sentinel_alg_wheat') === 'true';
    const savedShrimp = localStorage.getItem('sentinel_alg_shrimp') === 'true';
    const savedEgg = localStorage.getItem('sentinel_alg_egg') === 'true';
    const savedActive = localStorage.getItem('sentinel_timer_active');

    if (savedMeal) document.getElementById('mealTimeInput').value = savedMeal;
    if (savedSafe) {
      document.getElementById('safeHoursSlider').value = savedSafe;
      document.getElementById('safeHoursVal').innerText = parseFloat(savedSafe).toFixed(1) + '시간';
    }
    if (savedType) document.getElementById('mealTypeSelect').value = savedType;
    if (savedDesc) document.getElementById('mealDescInput').value = savedDesc;

    document.getElementById('algWheat').checked = savedWheat;
    document.getElementById('algShrimp').checked = savedShrimp;
    document.getElementById('algEgg').checked = savedEgg;

    isTimerActive = (savedActive !== 'false');
    if (!isTimerActive) renderStoppedTimer();
    else calcTimer();
    updateMealBadge();

    fetch('/api/timer/active')
      .then(r => r.json())
      .then(data => {
        if (data && data.meal_time) {
          document.getElementById('mealTimeInput').value = data.meal_time;
          document.getElementById('safeHoursSlider').value = data.safe_hours || 4.0;
          document.getElementById('safeHoursVal').innerText = parseFloat(data.safe_hours || 4.0).toFixed(1) + '시간';
          if (data.meal_type) document.getElementById('mealTypeSelect').value = data.meal_type;
          if (data.meal_desc !== undefined) document.getElementById('mealDescInput').value = data.meal_desc;

          const tags = data.allergen_tags || [];
          document.getElementById('algWheat').checked = tags.includes('밀가루');
          document.getElementById('algShrimp').checked = tags.includes('새우');
          document.getElementById('algEgg').checked = tags.includes('계란');

          isTimerActive = true;
          saveTimerToLocalStorage();
          updateMealBadge();
          calcTimer();
        }
      }).catch(() => {});
  }

  function saveTimerToLocalStorage() {
    localStorage.setItem('sentinel_meal_time', document.getElementById('mealTimeInput').value);
    localStorage.setItem('sentinel_safe_hours', document.getElementById('safeHoursSlider').value);
    localStorage.setItem('sentinel_meal_type', document.getElementById('mealTypeSelect').value);
    localStorage.setItem('sentinel_meal_desc', document.getElementById('mealDescInput').value);
    localStorage.setItem('sentinel_alg_wheat', document.getElementById('algWheat').checked);
    localStorage.setItem('sentinel_alg_shrimp', document.getElementById('algShrimp').checked);
    localStorage.setItem('sentinel_alg_egg', document.getElementById('algEgg').checked);
    localStorage.setItem('sentinel_timer_active', isTimerActive ? 'true' : 'false');
  }

  function getSelectedAllergens() {
    const arr = [];
    if (document.getElementById('algWheat').checked) arr.push('밀가루');
    if (document.getElementById('algShrimp').checked) arr.push('새우');
    if (document.getElementById('algEgg').checked) arr.push('계란');
    return arr;
  }

  function getSelectedCofactors() {
    const arr = [];
    if (document.getElementById('cofCold').checked) arr.push('감기');
    if (document.getElementById('cofPeriod').checked) arr.push('생리');
    if (document.getElementById('cofNsaids').checked) arr.push('NSAIDs');
    const fatigue = parseInt(document.getElementById('fatigueSlider').value, 10) || 1;
    if (fatigue >= 4) arr.push('고피로');
    return arr;
  }

  function updateMealBadge() {
    const type = document.getElementById('mealTypeSelect').value;
    const desc = document.getElementById('mealDescInput').value.trim();
    const row = document.getElementById('timerMealRow');
    const badge = document.getElementById('timerMealInfo');
    if (!isTimerActive) {
      row.style.display = 'none';
      return;
    }
    row.style.display = 'flex';
    const algs = getSelectedAllergens();
    const algSuffix = algs.length ? ` | 알레르겐: ${algs.join(', ')}` : '';
    badge.innerText = desc ? `[${type}] ${desc}${algSuffix}` : `[${type}] 메뉴 미기재${algSuffix}`;
  }

  // Requirement #1: 활성 타이머 식단 인라인 수정
  function openActiveMealEdit() {
    document.getElementById('editActiveMealType').value = document.getElementById('mealTypeSelect').value;
    document.getElementById('editActiveMealDesc').value = document.getElementById('mealDescInput').value;
    document.getElementById('editActiveAlgWheat').checked = document.getElementById('algWheat').checked;
    document.getElementById('editActiveAlgShrimp').checked = document.getElementById('algShrimp').checked;
    document.getElementById('editActiveAlgEgg').checked = document.getElementById('algEgg').checked;
    document.getElementById('activeMealEditPanel').style.display = 'block';
    document.getElementById('editActiveMealDesc').focus();
  }

  function closeActiveMealEdit() {
    document.getElementById('activeMealEditPanel').style.display = 'none';
  }

  function saveActiveMealEdit() {
    document.getElementById('mealTypeSelect').value = document.getElementById('editActiveMealType').value;
    document.getElementById('mealDescInput').value = document.getElementById('editActiveMealDesc').value.trim();
    document.getElementById('algWheat').checked = document.getElementById('editActiveAlgWheat').checked;
    document.getElementById('algShrimp').checked = document.getElementById('editActiveAlgShrimp').checked;
    document.getElementById('algEgg').checked = document.getElementById('editActiveAlgEgg').checked;
    closeActiveMealEdit();
    updateCurrentTimerOnly();
  }

  function updateCurrentTimerOnly() {
    const mealTimeVal = document.getElementById('mealTimeInput').value;
    if (!mealTimeVal) {
      alert('식사 종료 시각을 입력해 주세요.');
      return;
    }
    isTimerActive = true;
    saveTimerToLocalStorage();
    updateMealBadge();
    calcTimer();

    const payload = {
      meal_time: mealTimeVal,
      safe_hours: parseFloat(document.getElementById('safeHoursSlider').value),
      allergen_tags: getSelectedAllergens(),
      cofactor_tags: getSelectedCofactors(),
      meal_type: document.getElementById('mealTypeSelect').value,
      meal_desc: document.getElementById('mealDescInput').value.trim(),
      sync_history: true
    };
    fetch('/api/timer/active', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload)
    }).then(() => {
      loadTimerHistory();
    }).catch(() => {});
  }

  function onMealTimeChange() {
    isTimerActive = true;
    saveTimerToLocalStorage();
    calcTimer();
  }
  function onAllergenChange() {
    saveTimerToLocalStorage();
    updateMealBadge();
    calcTimer();
  }
  function updateSafeHourLabel() {
    const val = document.getElementById('safeHoursSlider').value;
    document.getElementById('safeHoursVal').innerText = parseFloat(val).toFixed(1) + '시간';
    saveTimerToLocalStorage();
    calcTimer();
  }
  function setNowMeal() {
    const now = new Date();
    const h = String(now.getHours()).padStart(2, '0');
    const m = String(now.getMinutes()).padStart(2, '0');
    document.getElementById('mealTimeInput').value = `${h}:${m}`;
    isTimerActive = true;
    saveTimerToLocalStorage();
    calcTimer();
    startTimerManual();
  }

  function startTimerManual() {
    const mealTimeVal = document.getElementById('mealTimeInput').value;
    if (!mealTimeVal) {
      alert('식사 종료 시각(필수)을 입력해 주세요.');
      document.getElementById('mealTimeInput').focus();
      return;
    }

    isTimerActive = true;
    saveTimerToLocalStorage();
    updateMealBadge();
    calcTimer();

    const allergens = getSelectedAllergens();
    const cofactors = getSelectedCofactors();
    const payload = {
      meal_time: mealTimeVal,
      safe_hours: parseFloat(document.getElementById('safeHoursSlider').value),
      allergen_tags: allergens,
      cofactor_tags: cofactors,
      meal_type: document.getElementById('mealTypeSelect').value,
      meal_desc: document.getElementById('mealDescInput').value.trim()
    };

    fetch('/api/timer/active', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload)
    }).then(() => {
      return fetch('/api/timer/history', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          meal_time: payload.meal_time,
          safe_hours: payload.safe_hours,
          allergen_tags: allergens,
          cofactor_tags: cofactors,
          meal_type: payload.meal_type,
          meal_desc: payload.meal_desc,
          zone: document.getElementById('timerZone').innerText,
          message: document.getElementById('timerDesc').innerText
        })
      });
    }).then(() => {
      loadTimerHistory();
    }).catch(() => {});
  }

  function resetTimerScreenOnly() {
    isTimerActive = false;
    saveTimerToLocalStorage();
    renderStoppedTimer();
    fetch('/api/timer/reset', { method: 'POST' }).catch(() => {});
  }

  function renderStoppedTimer() {
    document.getElementById('timerCard').className = 'timer-display timer-stopped';
    document.getElementById('timerZone').innerText = '타이머 정지됨';
    document.getElementById('timerClock').innerText = '--:--:--';
    document.getElementById('timerMealStartLabel').innerText = '--:--';
    document.getElementById('timerDangerEndLabel').innerText = '--:--';
    document.getElementById('timerTargetEndLabel').innerText = '--:--';
    document.getElementById('timerTotalHoursLabel').innerText = '-';
    document.getElementById('timerProgressFill').style.width = '0%';
    document.getElementById('timerDesc').innerText = '식사 종료 시각을 입력하고 [타이머 가동 및 이력 저장]을 누르세요.';
    document.getElementById('timerMealRow').style.display = 'none';
    document.getElementById('allergenAlert').style.display = 'none';
    const badge = document.getElementById('navTimerBadge');
    badge.className = 'nav-badge';
    badge.innerText = 'OFF';
  }

  function calcTimer() {
    if (!window.currentUser || !(window.currentUser.allowed_modes || []).includes("patient")) return;
    if (!isTimerActive) {
      renderStoppedTimer();
      return;
    }

    const mealVal = document.getElementById('mealTimeInput').value;
    if (!mealVal) return;

    const safeHours = parseFloat(document.getElementById('safeHoursSlider').value);
    const hasAllergen = document.getElementById('algWheat').checked ||
                        document.getElementById('algShrimp').checked ||
                        document.getElementById('algEgg').checked;
    const isCold = document.getElementById('cofCold').checked;
    const isPeriod = document.getElementById('cofPeriod').checked;
    const isNsaids = document.getElementById('cofNsaids').checked;
    const fatigue = parseInt(document.getElementById('fatigueSlider').value, 10) || 1;

    let buffer = 0.0;
    if (hasAllergen) buffer += 1.0;
    if (isCold || isPeriod || isNsaids || fatigue >= 4) buffer += 0.5;

    document.getElementById('allergenAlert').style.display = hasAllergen ? 'block' : 'none';

    const [mealH, mealM] = mealVal.split(':').map(Number);
    const now = new Date();
    let mealTime = new Date(now.getFullYear(), now.getMonth(), now.getDate(), mealH, mealM, 0);
    if (mealTime > now) mealTime.setDate(mealTime.getDate() - 1);

    const elapsedSeconds = (now - mealTime) / 1000;
    const elapsedHours = elapsedSeconds / 3600;
    const effectiveSafeHours = safeHours + buffer;
    const totalTargetSeconds = effectiveSafeHours * 3600;
    const remainingSeconds = Math.max(0, totalTargetSeconds - elapsedSeconds);

    const remH = String(Math.floor(remainingSeconds / 3600)).padStart(2, '0');
    const remM = String(Math.floor((remainingSeconds % 3600) / 60)).padStart(2, '0');
    const remS = String(Math.floor(remainingSeconds % 60)).padStart(2, '0');
    document.getElementById('timerClock').innerText = `${remH}:${remM}:${remS}`;

    // Requirement #7: 목표 완료 시각 및 2시간 극위험 종료 시각 표시
    const dangerEndTime = new Date(mealTime.getTime() + 2 * 3600 * 1000);
    const targetSafeTime = new Date(mealTime.getTime() + effectiveSafeHours * 3600 * 1000);

    document.getElementById('timerMealStartLabel').innerText = mealVal;
    document.getElementById('timerDangerEndLabel').innerText = formatTargetDateTime(dangerEndTime, now);
    document.getElementById('timerTargetEndLabel').innerText = formatTargetDateTime(targetSafeTime, now);
    document.getElementById('timerTotalHoursLabel').innerText =
      buffer > 0 ? `${effectiveSafeHours.toFixed(1)}h (기본 ${safeHours.toFixed(1)} + 가산 ${buffer.toFixed(1)})` : `${effectiveSafeHours.toFixed(1)}시간`;
    document.getElementById('timerProgressEndLabel').innerText = `목표 ${formatTargetDateTime(targetSafeTime, now)}`;

    const pct = Math.min(100, Math.max(0, (elapsedSeconds / totalTargetSeconds) * 100));
    document.getElementById('timerProgressFill').style.width = pct.toFixed(1) + '%';

    const card = document.getElementById('timerCard');
    const zoneEl = document.getElementById('timerZone');
    const descEl = document.getElementById('timerDesc');
    const navBadge = document.getElementById('navTimerBadge');

    if (elapsedHours < 2.0) {
      card.className = 'timer-display timer-danger';
      zoneEl.innerText = '극위험 구간 (DANGER) - 절대 운동 금지';
      descEl.innerText = '소화 초기 단계입니다. 댄스, 러닝 등 땀이 나는 활동을 절대 금지하세요.';
      navBadge.className = 'nav-badge badge-danger';
      navBadge.innerText = 'DANGER';
    } else if (elapsedHours < effectiveSafeHours) {
      card.className = 'timer-display timer-caution';
      zoneEl.innerText = '운동 주의 구간 (CAUTION)';
      descEl.innerText = '가벼운 보행만 가능합니다. 심박수 상승 및 유산소 운동은 목표 시각까지 피하세요.';
      navBadge.className = 'nav-badge badge-warning';
      navBadge.innerText = 'CAUTION';
    } else {
      card.className = 'timer-display timer-safe';
      zoneEl.innerText = '안전 구간 (SAFE)';
      descEl.innerText = '권장 소화 안전 시간이 경과했습니다. 정상적인 활동이 가능합니다.';
      navBadge.className = 'nav-badge badge-safe';
      navBadge.innerText = 'SAFE';
    }
    updateMealBadge();
  }

  // ------------------ 타이머 및 식단 이력 (조회 / 인라인 수정 / 삭제 / 페이징) ------------------
  const timerHistoryPageState = { page: 1, pageSize: 10 };

  function toggleTimerHistory() {
    const el = document.getElementById('historyTableContainer');
    const pg = document.getElementById('timerHistoryPagination');
    const nextVisible = (el.style.display === 'none');
    el.style.display = nextVisible ? 'block' : 'none';
    if (pg) pg.style.display = (nextVisible && cachedTimerHistory.length > 0) ? 'flex' : 'none';
  }

  function loadTimerHistory() {
    fetch('/api/timer/history?limit=500')
      .then(r => r.json())
      .then(logs => {
        cachedTimerHistory = logs || [];
        document.getElementById('historyCount').innerText = cachedTimerHistory.length;
        document.getElementById('navMealsBadge').innerText = cachedTimerHistory.length;
        renderTimerHistoryTable();
      }).catch(() => {});
  }

  function formatSafetyHoursCell(l) {
    const baseHrs = Number(l.safe_hours || 4.0);
    const algBuf = Number(l.allergen_buffer_hours || 0);
    const cofBuf = Number(l.cofactor_buffer_hours || 0);
    const effHrs = (l.effective_safe_hours !== undefined && l.effective_safe_hours !== null)
      ? Number(l.effective_safe_hours)
      : (baseHrs + algBuf + cofBuf);
    const cofTags = l.cofactor_tags || [];
    const parts = [`기본 ${baseHrs.toFixed(1)}`];
    if (algBuf > 0) parts.push(`알레르겐 +${algBuf.toFixed(1)}`);
    if (cofBuf > 0) parts.push(`컨디션 +${cofBuf.toFixed(1)}${cofTags.length ? `(${cofTags.join(',')})` : ''}`);

    if (algBuf > 0 || cofBuf > 0) {
      return `
        <div><strong style="color: var(--primary);">${effHrs.toFixed(1)}시간</strong></div>
        <div style="font-size: 0.7rem; color: var(--text-muted); white-space: nowrap;">${escapeHtml(parts.join(' / '))}</div>
      `;
    }
    return `<strong>${effHrs.toFixed(1)}시간</strong>`;
  }

  function renderMealHistoryRow(l, tablePrefix) {
    const tags = l.allergen_tags || [];
    const cofTags = l.cofactor_tags || [];
    const recDate = l.recorded_at ? String(l.recorded_at).slice(5, 16).replace('T', ' ') : '-';

    if (editingHistoryId === `${tablePrefix}_${l.id}`) {
      return `
        <tr style="background: #eff6ff;">
          <td data-label="기록일">${escapeHtml(recDate)}</td>
          <td data-label="끼니 / 메뉴">
            <div style="display:flex; gap:4px; width:100%;">
              <select id="edType_${tablePrefix}_${l.id}" style="width:88px; padding:4px; font-size:0.78rem; flex-shrink:0;">
                ${['아침','점심','저녁','간식/야식'].map(t => `<option value="${t}" ${l.meal_type===t?'selected':''}>${t}</option>`).join('')}
              </select>
              <input type="text" id="edDesc_${tablePrefix}_${l.id}" value="${escapeHtml(l.meal_desc || '')}" placeholder="식단 메뉴" style="padding:4px 6px; font-size:0.78rem;">
            </div>
          </td>
          <td data-label="식사 시각"><input type="time" id="edTime_${tablePrefix}_${l.id}" value="${escapeHtml(l.meal_time || '12:00')}" style="width:110px; padding:4px; font-size:0.78rem;"></td>
          <td data-label="안전 시간">
            <input type="number" step="0.5" min="2" max="6" id="edHrs_${tablePrefix}_${l.id}" value="${l.safe_hours || 4}" style="width:65px; padding:4px; font-size:0.78rem;" title="기본 안전 시간">
            <div style="margin-top:3px; display:flex; flex-wrap:wrap; gap:4px;">
              <label style="display:inline-flex; font-size:0.72rem;"><input type="checkbox" id="edCold_${tablePrefix}_${l.id}" ${cofTags.includes('감기')?'checked':''}>감기</label>
              <label style="display:inline-flex; font-size:0.72rem;"><input type="checkbox" id="edPeriod_${tablePrefix}_${l.id}" ${cofTags.includes('생리')?'checked':''}>생리</label>
              <label style="display:inline-flex; font-size:0.72rem;"><input type="checkbox" id="edNsaids_${tablePrefix}_${l.id}" ${cofTags.includes('NSAIDs')?'checked':''}>NSAIDs</label>
              <label style="display:inline-flex; font-size:0.72rem;"><input type="checkbox" id="edFatigue_${tablePrefix}_${l.id}" ${cofTags.includes('고피로')?'checked':''}>고피로</label>
            </div>
          </td>
          <td data-label="알레르겐">
            <div style="display:flex; flex-wrap:wrap; gap:6px;">
              <label style="display:inline-flex; font-size:0.75rem;"><input type="checkbox" id="edW_${tablePrefix}_${l.id}" ${tags.includes('밀가루')?'checked':''}>밀</label>
              <label style="display:inline-flex; font-size:0.75rem;"><input type="checkbox" id="edS_${tablePrefix}_${l.id}" ${tags.includes('새우')?'checked':''}>새우</label>
              <label style="display:inline-flex; font-size:0.75rem;"><input type="checkbox" id="edE_${tablePrefix}_${l.id}" ${tags.includes('계란')?'checked':''}>계란</label>
            </div>
          </td>
          <td data-label="관리" class="td-actions">
            <button class="btn-sm-edit" style="background:#059669; color:#fff;" onclick="saveHistoryRowEdit(${l.id}, '${tablePrefix}')">저장</button>
            <button class="btn-sm-del" style="background:#e2e8f0; color:#334155;" onclick="cancelHistoryRowEdit()">취소</button>
          </td>
        </tr>
      `;
    }

    const algHtml = tags.length
      ? tags.map(t => `<span class="pill pill-danger" style="margin-right:3px;">${escapeHtml(t)}</span>`).join('')
      : '<span style="color:var(--text-muted);">없음</span>';
    const safetyHtml = formatSafetyHoursCell(l);

    return `
      <tr>
        <td data-label="기록일" style="white-space:nowrap;">${escapeHtml(recDate)}</td>
        <td data-label="끼니 / 식단"><strong>[${escapeHtml(l.meal_type || '식사')}]</strong> ${escapeHtml(l.meal_desc || '-')}</td>
        <td data-label="식사 시각" style="white-space:nowrap;">${escapeHtml(l.meal_time)}</td>
        <td data-label="안전 시간">${safetyHtml}</td>
        <td data-label="알레르겐">${algHtml}</td>
        <td data-label="관리" class="td-actions" style="white-space:nowrap;">
          <button class="btn-sm-edit" onclick="startHistoryRowEdit(${l.id}, 'timer')">수정</button>
          <button class="btn-sm-del" onclick="deleteTimerHistory(${l.id})">삭제</button>
        </td>
      </tr>
    `;
  }

  function renderTimerHistoryTable() {
    const tbody = document.getElementById('historyTableBody');
    if (!cachedTimerHistory.length) {
      tbody.innerHTML = '<tr><td colspan="6" style="text-align: center; color: var(--text-muted);">이력이 없습니다.</td></tr>';
      renderPaginationBar('timerHistoryPagination', timerHistoryPageState, 0, renderTimerHistoryTable);
      return;
    }
    const { slice, total } = paginateList(cachedTimerHistory, timerHistoryPageState);
    tbody.innerHTML = slice.map(l => renderMealHistoryRow(l, 'timer')).join('');
    renderPaginationBar('timerHistoryPagination', timerHistoryPageState, total, renderTimerHistoryTable, [10, 20, 50]);
    const tableWrap = document.getElementById('historyTableContainer');
    const pg = document.getElementById('timerHistoryPagination');
    if (tableWrap && pg && tableWrap.style.display === 'none') {
      pg.style.display = 'none';
    }
  }

  function startHistoryRowEdit(id, prefix) {
    editingHistoryId = `${prefix}_${id}`;
    renderTimerHistoryTable();
  }

  function cancelHistoryRowEdit() {
    editingHistoryId = null;
    renderTimerHistoryTable();
  }

  function saveHistoryRowEdit(id, prefix) {
    const tags = [];
    if (document.getElementById(`edW_${prefix}_${id}`).checked) tags.push('밀가루');
    if (document.getElementById(`edS_${prefix}_${id}`).checked) tags.push('새우');
    if (document.getElementById(`edE_${prefix}_${id}`).checked) tags.push('계란');

    const cofTags = [];
    if (document.getElementById(`edCold_${prefix}_${id}`)?.checked) cofTags.push('감기');
    if (document.getElementById(`edPeriod_${prefix}_${id}`)?.checked) cofTags.push('생리');
    if (document.getElementById(`edNsaids_${prefix}_${id}`)?.checked) cofTags.push('NSAIDs');
    if (document.getElementById(`edFatigue_${prefix}_${id}`)?.checked) cofTags.push('고피로');

    const payload = {
      id: id,
      meal_type: document.getElementById(`edType_${prefix}_${id}`).value,
      meal_desc: document.getElementById(`edDesc_${prefix}_${id}`).value.trim(),
      meal_time: document.getElementById(`edTime_${prefix}_${id}`).value,
      safe_hours: parseFloat(document.getElementById(`edHrs_${prefix}_${id}`).value) || 4.0,
      allergen_tags: tags,
      cofactor_tags: cofTags
    };

    fetch('/api/timer/history/update', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload)
    })
    .then(r => r.json())
    .then(res => {
      if (res.status === 'updated') {
        editingHistoryId = null;
        loadTimerHistory();
        loadMealAnalytics();
        initTimerState();
      } else {
        alert('수정에 실패했습니다.');
      }
    }).catch(err => alert('수정 오류: ' + err));
  }

  function deleteTimerHistory(id) {
    if (!confirm('이 식단/타이머 기록을 삭제하시겠습니까?')) return;
    fetch('/api/timer/history/delete', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ id: id })
    })
    .then(r => r.json())
    .then(res => {
      if (res.status === 'deleted') {
        loadTimerHistory();
        loadMealAnalytics();
      } else {
        alert('삭제 실패');
      }
    }).catch(err => alert('삭제 오류: ' + err));
  }

