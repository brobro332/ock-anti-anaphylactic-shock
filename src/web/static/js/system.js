// Data Integrity Verification, Backup Export & Restore

  // ------------------ 시스템 데이터 백업 및 검증 (Requirement #11) ------------------
  function formatBytes(bytes) {
    if (!bytes) return '0 B';
    if (bytes < 1024) return bytes + ' B';
    if (bytes < 1024 * 1024) return (bytes / 1024).toFixed(1) + ' KB';
    return (bytes / (1024 * 1024)).toFixed(2) + ' MB';
  }

  let cachedSysEpVals = [];
  let cachedBackupsList = [];
  const sysEpValPageState = { page: 1, pageSize: 10 };
  const backupsPageState = { page: 1, pageSize: 10 };

  function renderSysEpValTable() {
    const epArea = document.getElementById('sysEpisodeValidationArea');
    if (!cachedSysEpVals.length) {
      epArea.style.display = 'none';
      renderPaginationBar('sysEpValPagination', sysEpValPageState, 0, renderSysEpValTable);
      return;
    }
    epArea.style.display = 'block';
    const { slice, total } = paginateList(cachedSysEpVals, sysEpValPageState);
    document.getElementById('sysEpValBody').innerHTML = slice.map(ev => `
      <tr>
        <td data-label="에피소드 ID">${escapeHtml(ev.episode_id)}</td>
        <td data-label="발생일">${escapeHtml(ev.incident_date)}</td>
        <td data-label="정합성"><span class="pill ${ev.is_valid ? 'pill-safe' : 'pill-danger'}">${ev.is_valid ? '유효' : '오류'}</span></td>
        <td data-label="WAO 기준"><span class="pill ${ev.wao_met ? 'pill-warning' : 'pill-neutral'}">${ev.wao_met ? '2계통 이상 (WAO 참고)' : '단일 계통'}</span></td>
        <td data-label="오류/경고">오류 ${ev.errors.length} / 경고 ${ev.warnings.length}</td>
      </tr>
    `).join('');
    renderPaginationBar('sysEpValPagination', sysEpValPageState, total, renderSysEpValTable, [10, 20, 50]);
  }

  function renderBackupsTable() {
    const tbody = document.getElementById('backupsTableBody');
    if (!cachedBackupsList.length) {
      tbody.innerHTML = '<tr><td colspan="5" style="text-align: center; color: var(--text-muted);">보관된 스냅샷이 없습니다.</td></tr>';
      renderPaginationBar('backupsPagination', backupsPageState, 0, renderBackupsTable);
      return;
    }
    const { slice, total } = paginateList(cachedBackupsList, backupsPageState);
    tbody.innerHTML = slice.map(b => `
      <tr>
        <td data-label="파일명"><strong>${escapeHtml(b.filename)}</strong></td>
        <td data-label="유형"><span class="pill pill-info">${escapeHtml(b.type)}</span></td>
        <td data-label="크기" style="white-space:nowrap;">${formatBytes(b.size_bytes)}</td>
        <td data-label="생성 일시" style="white-space:nowrap;">${escapeHtml(b.modified_at)}</td>
        <td data-label="관리" class="td-actions" style="white-space:nowrap;">
          <a href="/api/system/backup/download?file=${encodeURIComponent(b.filename)}" class="btn-sm-edit" style="text-decoration:none;">다운로드</a>
          ${b.filename.endsWith('.db') ? `<button class="btn-sm-del" style="background:#fef3c7; color:#92400e;" onclick="restoreFromSnapshot('${escapeHtml(b.filename)}')">복원</button>` : ''}
        </td>
      </tr>
    `).join('');
    renderPaginationBar('backupsPagination', backupsPageState, total, renderBackupsTable, [10, 20, 50]);
  }

  function runSystemVerify() {
    fetch('/api/system/verify')
      .then(r => r.json())
      .then(data => {
        const badge = document.getElementById('sysHealthBadge');
        if (data.overall_status === 'HEALTHY') {
          badge.className = 'pill pill-safe';
          badge.innerText = '전체 정상 (HEALTHY)';
        } else {
          badge.className = 'pill pill-warning';
          badge.innerText = '점검 필요';
        }
        document.getElementById('sysCheckedAt').innerText = `최근 검증 시각: ${data.checked_at} | DB 크기: ${formatBytes(data.db_size_bytes)}`;

        const tc = data.table_counts || {};
        document.getElementById('sysTableCountsGrid').innerHTML = `
          <div class="stat-box"><div class="stat-label">에피소드 (DB / hist)</div><div class="stat-value">${tc.episodes || 0} / ${(data.hist_files || []).length}</div></div>
          <div class="stat-box"><div class="stat-label">식단/타이머 이력</div><div class="stat-value">${tc.timer_history_logs || 0}건</div></div>
          <div class="stat-box"><div class="stat-label">컨디션 로그</div><div class="stat-value">${tc.condition_status_logs || 0}건</div></div>
          <div class="stat-box"><div class="stat-label">타임라인 이벤트</div><div class="stat-value">${tc.timeline_events || 0}건</div></div>
        `;

        const tbody = document.getElementById('sysVerifyTableBody');
        tbody.innerHTML = (data.checks || []).map(c => {
          const cls = c.status === 'PASS' ? 'pill-safe' : (c.status === 'WARN' ? 'pill-warning' : 'pill-danger');
          return `
            <tr>
              <td data-label="검증 항목"><strong>${escapeHtml(c.name)}</strong></td>
              <td data-label="상태"><span class="pill ${cls}">${escapeHtml(c.status)}</span></td>
              <td data-label="상세 결과">${escapeHtml(c.detail)}</td>
            </tr>
          `;
        }).join('');

        cachedSysEpVals = data.episode_validations || [];
        renderSysEpValTable();
      }).catch(err => alert('검증 실행 오류: ' + err));
  }

  function loadBackupsList() {
    fetch('/api/system/backups')
      .then(r => r.json())
      .then(data => {
        cachedBackupsList = data.backups || [];
        renderBackupsTable();
      }).catch(() => {});
  }

  function createSnapshotBackup() {
    fetch('/api/system/backup', { method: 'POST' })
      .then(r => r.json())
      .then(res => {
        if (res.status === 'created') {
          alert(`스냅샷 생성 완료: ${res.filename} (${formatBytes(res.size_bytes)})`);
          loadBackupsList();
          runSystemVerify();
        } else {
          alert('스냅샷 생성 실패: ' + (res.error || '오류'));
        }
      }).catch(err => alert('오류: ' + err));
  }

  function restoreFromSnapshot(filename) {
    if (!confirm(`[${filename}] 스냅샷으로 SQLite DB를 복원하시겠습니까?\n(현재 DB는 복원 직전 자동으로 안전 스냅샷 백업됩니다.)`)) return;
    fetch('/api/system/backup/restore-snapshot', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ filename: filename })
    })
    .then(r => r.json())
    .then(res => {
      if (res.status === 'restored') {
        alert(`복원 완료 (사전 백업: ${res.pre_restore_snapshot})`);
        runSystemVerify();
        loadBackupsList();
      } else {
        alert('복원 실패: ' + (res.error || '오류'));
      }
    }).catch(err => alert('복원 오류: ' + err));
  }

  function verifyUploadedBackupJson() {
    const fileInput = document.getElementById('backupJsonFileInput');
    const file = fileInput.files && fileInput.files[0];
    if (!file) {
      alert('검증할 JSON 백업 파일을 먼저 선택해 주세요.');
      return;
    }
    const reader = new FileReader();
    reader.onload = function(e) {
      try {
        const rawText = String(e.target.result || '').replace(/^\uFEFF/, '');
        JSON.parse(rawText); // 클라이언트 측 JSON 문법 사전 확인 (원본 숫자 형식 보존을 위해 원문 그대로 전송)
        fetch('/api/system/backup/verify-json', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: rawText
        })
        .then(r => r.json())
        .then(res => {
          const box = document.getElementById('backupVerifyResultBox');
          box.style.display = 'block';
          const restoreBtn = document.getElementById('btnRestoreVerifiedJson');
          if (res.is_valid) {
            uploadedBackupPayload = rawText;
            restoreBtn.disabled = false;
            box.style.background = '#ecfdf5';
            box.style.border = '1px solid #86efac';
            box.style.color = '#065f46';
            box.innerHTML = `
              <strong>[검증 통과] SHA-256 체크섬 일치 (무결성 확인 완료)</strong><br>
              생성 시각: ${escapeHtml(res.exported_at)} | 스키마 v${escapeHtml(res.schema_version)}<br>
              포함 데이터: 에피소드 마크다운 ${res.counts.hist_markdowns}건, 컨디션 로그 ${res.counts.condition_status_logs}건, 식단/타이머 이력 ${res.counts.timer_history_logs}건
            `;
          } else {
            uploadedBackupPayload = null;
            restoreBtn.disabled = true;
            box.style.background = '#fef2f2';
            box.style.border = '1px solid #fca5a5';
            box.style.color = '#991b1b';
            box.innerHTML = `<strong>[검증 실패]</strong><br>${(res.errors || []).map(escapeHtml).join('<br>')}`;
          }
        }).catch(err => alert('검증 통신 오류: ' + err));
      } catch (parseErr) {
        alert('JSON 형식이 올바르지 않습니다: ' + parseErr.message);
      }
    };
    reader.readAsText(file, 'utf-8');
  }

  function restoreUploadedBackupJson() {
    if (!uploadedBackupPayload) return;
    if (!confirm('검증된 JSON 백업으로 전체 데이터를 복원하시겠습니까?\n(현재 DB는 사전 자동 스냅샷으로 보존됩니다.)')) return;
    fetch('/api/system/backup/restore-json', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: uploadedBackupPayload
    })
    .then(r => r.json())
    .then(res => {
      if (res.status === 'restored') {
        alert(`복원 완료!\n사전 백업: ${res.pre_restore_snapshot}\n에피소드 ${res.rehydrated_episodes}건, 컨디션 ${res.restored_condition_logs}건, 식단 ${res.restored_timer_logs}건 복원됨`);
        uploadedBackupPayload = null;
        document.getElementById('btnRestoreVerifiedJson').disabled = true;
        runSystemVerify();
        loadBackupsList();
        loadTimerHistory();
        loadConditionHistory();
      } else {
        alert('복원 실패: ' + JSON.stringify(res));
      }
    }).catch(err => alert('복원 오류: ' + err));
  }

