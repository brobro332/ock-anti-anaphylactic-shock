// Physician Longitudinal & Per-Episode Clinical Reports, Renderer & A4 Print

  // ------------------ 의사용 보고서 모드 전환 (추이 종합 vs 일자별 상세) ------------------
  function switchReportMode(mode) {
    currentReportMode = mode;
    document.getElementById('tabBtnSummaryReport').classList.toggle('active', mode === 'summary');
    document.getElementById('tabBtnEpisodeReport').classList.toggle('active', mode === 'episode');
    document.getElementById('episodeSelectorCard').style.display = (mode === 'episode') ? 'block' : 'none';
    document.getElementById('btnEditEpisodeTop').style.display = (mode === 'episode') ? 'inline-flex' : 'none';
    if (mode === 'summary') {
      document.getElementById('episodeEditArea').style.display = 'none';
      loadSummaryReport();
    } else {
      loadEpisodes();
    }
  }

  function refreshCurrentReport() {
    if (currentReportMode === 'summary') {
      loadSummaryReport();
    } else {
      loadEpisodes();
    }
  }

  function loadSummaryReport() {
    fetch('/api/report/summary')
      .then(r => {
        if (!r.ok) throw new Error('HTTP ' + r.status);
        return r.text();
      })
      .then(text => {
        document.getElementById('reportBox').innerHTML = renderMedicalReportHtml(text, '누적 추이 종합 보고서');
      })
      .catch(err => {
        document.getElementById('reportBox').innerHTML = `<div style="color: var(--danger); padding: 16px;">추이 종합 보고서를 불러오지 못했습니다: ${escapeHtml(err.message)}</div>`;
      });
  }

  // ------------------ 일자별 기록 직접 수정 ------------------
  function startEditEpisode() {
    if (!selectedEpisodeId) {
      alert('수정할 에피소드를 먼저 선택해 주세요.');
      return;
    }
    fetch(`/api/episode/raw?episode_id=${encodeURIComponent(selectedEpisodeId)}`)
      .then(r => {
        if (!r.ok) throw new Error('파일을 불러오지 못했습니다.');
        return r.json();
      })
      .then(data => {
        document.getElementById('editEpisodeMarkdown').value = data.markdown;
        document.getElementById('editEpisodeFilenameBadge').innerText = data.filename || `${selectedEpisodeId}.md`;
        const editArea = document.getElementById('episodeEditArea');
        editArea.style.display = 'block';
        editArea.scrollIntoView({ behavior: 'smooth' });
      })
      .catch(err => alert('기록 불러오기 실패: ' + err.message));
  }

  function cancelEditEpisode() {
    document.getElementById('episodeEditArea').style.display = 'none';
  }

  function saveEditedEpisode() {
    const updatedMarkdown = document.getElementById('editEpisodeMarkdown').value.trim();
    if (!updatedMarkdown) {
      alert('내용이 비어있습니다.');
      return;
    }
    fetch('/api/save-episode', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ markdown: updatedMarkdown, date_key: selectedEpisodeId })
    })
    .then(r => r.json())
    .then(res => {
      if (res.status === 'success') {
        alert(`[수정 완료] ${res.saved_file} 저장 및 SQLite DB 재적재가 완료되었습니다.`);
        document.getElementById('episodeEditArea').style.display = 'none';
        loadEpisodes();
      } else {
        alert('저장 실패: ' + (res.error || '알 수 없는 오류'));
      }
    })
    .catch(err => alert('수정 통신 오류: ' + err));
  }

  // ------------------ 공식 서류형 임상 보고서 HTML 렌더러 (표 깨짐 완전 수정 + 2단 메타표) ------------------
  function renderMedicalReportHtml(md, docLabel) {
    if (!md || md.trim().length === 0) {
      return '<div style="color: var(--text-muted); padding: 24px; text-align: center;">등록된 진료 기록이 없습니다.</div>';
    }

    const lines = md.split(/\r?\n/);
    const html = [];
    let inTable = false;
    let inCodeBlock = false;
    let codeFenceChar = '';
    let codeFenceLen = 0;
    let codeBlockLines = [];
    let tableRows = [];
    let metaRows = [];
    let orderedListItems = [];

    function formatInline(text) {
      let safe = escapeHtml(text).replace(/&lt;br\s*\/?&gt;/gi, '<br>');
      return safe
        .replace(/\[첨부됨\]/g, '<span class="med-badge-inline med-badge-safe">사진 첨부</span>')
        .replace(/\[없음\]/g, '<span style="color:#64748b;">미첨부</span>')
        .replace(/\[[xX]\]/g, '<span class="chk-box chk-checked" title="체크됨">V</span>')
        .replace(/\[\s?\]/g, '<span class="chk-box chk-unchecked" title="미체크"></span>')
        .replace(/\*\*(.*?)\*\*/g, '<strong>$1</strong>')
        .replace(/\*(.*?)\*/g, '<em>$1</em>');
    }

    function flushMetaRows() {
      if (metaRows.length === 0) return;
      html.push('<table class="med-meta-table"><tbody>');
      for (let i = 0; i < metaRows.length; i += 2) {
        const a = metaRows[i];
        const b = metaRows[i + 1];
        if (b) {
          html.push(`<tr><th>${formatInline(a.k)}</th><td>${formatInline(a.v)}</td><th>${formatInline(b.k)}</th><td>${formatInline(b.v)}</td></tr>`);
        } else {
          html.push(`<tr><th>${formatInline(a.k)}</th><td colspan="3">${formatInline(a.v)}</td></tr>`);
        }
      }
      html.push('</tbody></table>');
      metaRows = [];
    }

    function flushOrderedList() {
      if (orderedListItems.length === 0) return;
      html.push('<ol class="med-ol">' + orderedListItems.map(item => `<li>${formatInline(item)}</li>`).join('') + '</ol>');
      orderedListItems = [];
    }

    function parseMarkdownTableRow(rawRow) {
      let trimmed = rawRow.trim();
      if (trimmed.startsWith('|')) trimmed = trimmed.slice(1);
      if (trimmed.endsWith('|')) trimmed = trimmed.slice(0, -1);
      return trimmed.split('|').map(c => c.trim());
    }

    function isSeparatorRow(rawRow) {
      const stripped = rawRow.replace(/[\s|:-]/g, '');
      return stripped.length === 0 && rawRow.includes('-');
    }

    function flushTable() {
      if (!inTable || tableRows.length === 0) return;
      const validRows = tableRows.filter(r => !isSeparatorRow(r));
      if (validRows.length === 0) {
        inTable = false;
        tableRows = [];
        return;
      }

      const headerCells = parseMarkdownTableRow(validRows[0]);
      const colCount = headerCells.length;

      html.push('<div class="report-table-wrapper"><table class="med-table">');
      html.push('<thead><tr>' + headerCells.map(c => `<th>${formatInline(c)}</th>`).join('') + '</tr></thead><tbody>');

      for (let rIdx = 1; rIdx < validRows.length; rIdx++) {
        let cells = parseMarkdownTableRow(validRows[rIdx]);
        while (cells.length < colCount) cells.push('');
        if (cells.length > colCount) {
          cells = cells.slice(0, colCount - 1).concat([cells.slice(colCount - 1).join(' / ')]);
        }
        html.push('<tr>' + cells.map((c, colIdx) => {
          let formatted = formatInline(c);
          const plain = c.replace(/\*/g, '').trim();
          const colHeader = (headerCells[colIdx] || '').trim();
          const isBadgeCol = colHeader.includes('기록 상태') || colHeader.includes('계통 분류') || colHeader.includes('주의도') || colHeader.includes('중증도') || colHeader.includes('에피네프린');
          if (isBadgeCol && !formatted.includes('<br>')) {
            if (plain.includes('시야') || plain.includes('실신') || plain.includes('주의 관찰') || plain.includes('심각') || plain.includes('위험')) {
              formatted = `<span class="med-badge-inline med-badge-warning">${formatted}</span>`;
            } else if (plain.includes('증상 보고됨') || plain.includes('2개 이상 계통')) {
              formatted = `<span class="med-badge-inline med-badge-neutral">${formatted}</span>`;
            } else if (plain === '미보고' || plain === '정상' || plain.startsWith('투여')) {
              formatted = `<span class="med-badge-inline med-badge-safe">${formatted}</span>`;
            }
          } else if (formatted.includes('<br>')) {
            const subLines = formatted.split('<br>').map(s => s.trim()).filter(Boolean);
            let underLabel = false;
            formatted = subLines.map(sl => {
              if (/^<strong>(증상|조치):?<\/strong>$/.test(sl) || /^(증상|조치):$/.test(sl)) {
                underLabel = true;
                return `<div class="med-cell-label">${sl}</div>`;
              }
              if (/^(•|-)\s*/.test(sl)) {
                return `<div class="med-cell-bullet">${sl}</div>`;
              }
              return `<div class="${underLabel ? 'med-cell-line' : ''}">${sl}</div>`;
            }).join('');
          }
          return `<td>${formatted}</td>`;
        }).join('') + '</tr>');
      }
      html.push('</tbody></table></div>');
      inTable = false;
      tableRows = [];
    }

    function flushCodeBlock() {
      if (!inCodeBlock) return;
      html.push(`<pre class="med-raw-block">${escapeHtml(codeBlockLines.join('\n'))}</pre>`);
      inCodeBlock = false;
      codeFenceChar = '';
      codeFenceLen = 0;
      codeBlockLines = [];
    }

    const todayLabel = (typeof getLocalDateStr === 'function') ? getLocalDateStr() : new Date().toISOString().slice(0, 10);

    for (let i = 0; i < lines.length; i++) {
      const rawLine = lines[i];
      const line = rawLine.trim();

      if (inCodeBlock) {
        const closeRe = new RegExp(`^${codeFenceChar}{${codeFenceLen},}\\s*$`);
        if (closeRe.test(line)) {
          flushCodeBlock();
        } else {
          codeBlockLines.push(rawLine);
        }
        continue;
      }

      const openFenceMatch = line.match(/^(`{3,}|~{3,})/);
      if (openFenceMatch) {
        flushTable();
        flushMetaRows();
        flushOrderedList();
        inCodeBlock = true;
        codeFenceChar = openFenceMatch[1][0];
        codeFenceLen = openFenceMatch[1].length;
        codeBlockLines = [];
        continue;
      }

      if (line.startsWith('|')) {
        flushMetaRows();
        flushOrderedList();
        inTable = true;
        tableRows.push(line);
        continue;
      } else if (inTable) {
        const prevRow = tableRows[tableRows.length - 1] || '';
        if (line.length > 0 && !prevRow.endsWith('|') && !line.startsWith('#') && line !== '---') {
          tableRows[tableRows.length - 1] = prevRow + '<br>' + line;
          continue;
        }
        flushTable();
      }

      const bulletKvMatch = line.match(/^\*\s+\*\*(.+?):\*\*\s*(.*)$/);
      if (bulletKvMatch) {
        flushOrderedList();
        metaRows.push({ k: bulletKvMatch[1].trim(), v: bulletKvMatch[2].trim() });
        continue;
      } else {
        flushMetaRows();
      }

      const olMatch = line.match(/^\d+\.\s+(.*)$/);
      if (olMatch) {
        orderedListItems.push(olMatch[1].trim());
        continue;
      } else {
        flushOrderedList();
      }

      if (line.startsWith('# ')) {
        const title = line.substring(2).trim();
        html.push(`
          <div class="med-report-header">
            <div>
              <div class="med-report-emblem">CLINICAL SUMMARY DOCUMENT | ${escapeHtml(docLabel || '전문의 진료 참고용')}</div>
              <h1 class="med-report-title">${formatInline(title)}</h1>
            </div>
            <div class="med-report-meta-stamp">
              출력 기준일: ${todayLabel}<br>
              참고 기준: WAO 2020 (최종 판단: 전문의)
            </div>
          </div>
        `);
      } else if (line.startsWith('> ')) {
        html.push(`<div class="med-doctor-notice">${formatInline(line.substring(2).trim())}</div>`);
      } else if (line.startsWith('## ')) {
        html.push(`<h2 class="med-h2">${formatInline(line.substring(3).trim())}</h2>`);
      } else if (line.startsWith('### ')) {
        html.push(`<h3 class="med-h3">${formatInline(line.substring(4).trim())}</h3>`);
      } else if (line.startsWith('* ')) {
        html.push(`<div class="med-bullet">- ${formatInline(line.substring(2).trim())}</div>`);
      } else if (line === '---') {
        // 섹션 제목 박스가 이미 시각적 구분을 제공하므로 과도한 여백/선 최소화
      } else if (line.length > 0) {
        html.push(`<p style="margin: 4px 0;">${formatInline(line)}</p>`);
      }
    }

    flushCodeBlock();
    flushTable();
    flushMetaRows();
    flushOrderedList();
    return html.join('');
  }


  // ------------------ 에피소드 목록 (페이징) 및 개별 보고서 ------------------
  let cachedEpisodesList = [];
  const episodeListPageState = { page: 1, pageSize: 6 };

  function renderEpisodeCards() {
    const listEl = document.getElementById('episodeList');
    if (!cachedEpisodesList || cachedEpisodesList.length === 0) {
      listEl.innerHTML = '<div style="color: var(--text-muted); padding: 8px;">등록된 에피소드 기록이 없습니다.</div>';
      renderPaginationBar('episodeListPagination', episodeListPageState, 0, renderEpisodeCards, [6, 12, 24]);
      return;
    }
    const { slice, total } = paginateList(cachedEpisodesList, episodeListPageState);
    listEl.innerHTML = '';
    slice.forEach(ep => {
      const card = document.createElement('div');
      card.className = `episode-card ${ep.id === selectedEpisodeId ? 'selected' : ''}`;
      card.onclick = () => {
        selectedEpisodeId = ep.id;
        renderEpisodeCards();
        if (currentReportMode === 'episode') loadReport(selectedEpisodeId);
      };
      const organBadge = ep.is_anaphylaxis_suspected
        ? `<span class="pill pill-warning">다발 계통 (${ep.affected_organ_count}계통)</span>`
        : `<span class="pill pill-neutral">단일 계통 (${ep.affected_organ_count}계통)</span>`;
      const epipenBadge = ep.epinephrine_used
        ? `<span class="pill pill-safe">에피네프린 투여</span>`
        : `<span class="pill pill-neutral">에피네프린 미사용</span>`;
      card.innerHTML = `
        <div class="episode-card-header">
          <span class="episode-date">${escapeHtml(ep.incident_date)}</span>
          <span class="episode-time">${escapeHtml(ep.onset_time)}</span>
        </div>
        <div class="episode-triggers"><strong>추정 유발:</strong> ${escapeHtml(ep.suspected_triggers || '미기재')}</div>
        <div class="episode-badges">${organBadge}${epipenBadge}</div>
      `;
      listEl.appendChild(card);
    });
    renderPaginationBar('episodeListPagination', episodeListPageState, total, renderEpisodeCards, [6, 12, 24]);
  }

  function loadEpisodes() {
    fetch('/api/episodes')
      .then(r => { if (!r.ok) throw new Error('HTTP ' + r.status); return r.json(); })
      .then(episodes => {
        cachedEpisodesList = episodes || [];
        if (cachedEpisodesList.length === 0) {
          renderEpisodeCards();
          if (currentReportMode === 'episode') {
            document.getElementById('reportBox').innerHTML = '<div style="text-align: center; color: var(--text-muted); padding: 28px;">등록된 기록이 없습니다.</div>';
          }
          return;
        }
        if (!selectedEpisodeId || !cachedEpisodesList.some(e => e.id === selectedEpisodeId)) {
          selectedEpisodeId = cachedEpisodesList[0].id;
        }
        renderEpisodeCards();
        if (currentReportMode === 'episode') loadReport(selectedEpisodeId);
      })
      .catch(err => {
        document.getElementById('episodeList').innerHTML = `<div style="color: var(--danger);">기록 로드 오류 (${escapeHtml(err.message)})</div>`;
      });
  }

  function loadReport(episodeId) {
    const url = episodeId ? `/api/report?episode_id=${encodeURIComponent(episodeId)}` : '/api/report';
    fetch(url)
      .then(r => { if (!r.ok) throw new Error('HTTP ' + r.status); return r.text(); })
      .then(text => {
        document.getElementById('reportBox').innerHTML = renderMedicalReportHtml(text, `일자별 상세 보고서 (${episodeId || '최신'})`);
      })
      .catch(err => {
        document.getElementById('reportBox').innerHTML = `<div style="color: var(--danger); padding: 16px;">보고서 로드 실패: ${escapeHtml(err.message)}</div>`;
      });
  }

  function syncEpisodes() {
    fetch('/api/rehydrate', { method: 'POST' })
      .then(r => r.json())
      .then(data => {
        alert(`hist 폴더 동기화 완료: ${data.rehydrated_count}건 적재되었습니다.`);
        refreshCurrentReport();
      })
      .catch(err => alert('동기화 실패: ' + err.message));
  }

  function syncEpisodesAndVerify() {
    fetch('/api/rehydrate', { method: 'POST' })
      .then(r => r.json())
      .then(data => {
        alert(`1초 재해 복구 완료: ${data.rehydrated_count}개의 에피소드가 재적재되었습니다.`);
        runSystemVerify();
      })
      .catch(err => alert('재해 복구 실패: ' + err.message));
  }

  // ------------------ A4 공식 서류 인쇄 ------------------
  function printReport() {
    const reportHtml = document.getElementById('reportBox').innerHTML;
    const printWin = window.open('', '_blank');
    printWin.document.write(`
      <!DOCTYPE html>
      <html lang="ko">
        <head>
          <meta charset="UTF-8">
          <title>아나필락시스 임상 요약 보고서 (A4)</title>
          <style>
            * { box-sizing: border-box; margin: 0; padding: 0; }
            body { font-family: -apple-system, BlinkMacSystemFont, "Pretendard", "Noto Sans KR", sans-serif; color: #0f172a; font-size: 11.5px; line-height: 1.4; padding: 14px; }
            .med-report-header { border-bottom: 2px solid #0f172a; padding-bottom: 7px; margin-bottom: 9px; display: flex; justify-content: space-between; align-items: flex-end; }
            .med-report-emblem { font-size: 9.5px; font-weight: 800; color: #1e3a8a; margin-bottom: 2px; }
            .med-report-title { font-size: 14.5px; font-weight: 800; }
            .med-report-meta-stamp { font-size: 10px; color: #475569; text-align: right; }
            .med-doctor-notice { background: #f8fafc; border: 1px solid #cbd5e1; border-left: 3px solid #1e40af; padding: 5px 8px; margin-bottom: 8px; font-size: 10.5px; }
            .med-h2 { font-size: 12px; font-weight: 800; margin: 9px 0 4px 0; padding: 2px 7px; background: #f1f5f9; border-left: 3px solid #0f172a; border-bottom: 1px solid #cbd5e1; -webkit-print-color-adjust: exact; print-color-adjust: exact; }
            .med-h3 { font-size: 11px; font-weight: 700; margin: 6px 0 3px 0; }
            .med-meta-table, .med-table { width: 100%; border-collapse: collapse; margin: 4px 0 7px 0; font-size: 11px; }
            .med-meta-table th, .med-table th { background: #f1f5f9; font-weight: 700; text-align: left; padding: 4px 6px; border: 1px solid #94a3b8; -webkit-print-color-adjust: exact; print-color-adjust: exact; }
            .med-meta-table td, .med-table td { padding: 4px 6px; border: 1px solid #94a3b8; vertical-align: top; }
            .med-cell-label { font-weight: 800; color: #0f172a; margin-top: 3px; }
            .med-cell-label:first-child { margin-top: 0; }
            .med-cell-bullet { padding-left: 14px; text-indent: -9px; line-height: 1.42; }
            .med-cell-line { padding-left: 14px; line-height: 1.42; }
            .med-meta-table th { width: 16%; white-space: nowrap; }
            .med-meta-table td { width: 34%; }
            .med-ol { margin: 4px 0 6px 16px; font-size: 11px; }
            .med-ol li { margin-bottom: 2px; }
            .med-bullet { font-size: 11px; padding: 1px 0; }
            .med-badge-inline { display: inline-block; padding: 1px 5px; border-radius: 3px; font-size: 10px; font-weight: 700; -webkit-print-color-adjust: exact; print-color-adjust: exact; }
            .med-badge-danger { background: #fee2e2; color: #991b1b; border: 1px solid #fca5a5; }
            .med-badge-warning { background: #fef3c7; color: #92400e; border: 1px solid #fcd34d; }
            .med-badge-safe { background: #dcfce7; color: #166534; border: 1px solid #86efac; }
            .med-badge-neutral { background: #f1f5f9; color: #334155; border: 1px solid #cbd5e1; }
            .med-raw-block { background: #f8fafc; border: 1px solid #94a3b8; border-left: 3px solid #334155; padding: 7px 9px; margin: 4px 0 7px 0; font-family: inherit; font-size: 10.5px; line-height: 1.42; white-space: pre-wrap; word-break: break-word; -webkit-print-color-adjust: exact; print-color-adjust: exact; }
            .chk-box { display: inline-flex; align-items: center; justify-content: center; width: 13px; height: 13px; border-radius: 2px; vertical-align: -2px; margin: 0 2px; font-size: 9px; font-weight: 900; -webkit-print-color-adjust: exact; print-color-adjust: exact; }
            .chk-box.chk-checked { background: #1d4ed8 !important; border: 1px solid #1e40af !important; color: #fff !important; }
            .chk-box.chk-unchecked { background: #fff !important; border: 1px solid #64748b !important; color: transparent !important; }
            @media print {
              body { padding: 0; }
              @page { size: A4; margin: 10mm; }
            }
          </style>
        </head>
        <body>
          ${reportHtml}
          <script>window.onload = function() { window.print(); };<\/script>
        </body>
      </html>
    `);
    printWin.document.close();
  }

