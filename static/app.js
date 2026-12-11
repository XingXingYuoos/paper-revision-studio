/* Paper Revision Studio v2.0.2 — Three-Pane Precision Revision Studio Controller */
(function () {
  'use strict';

  const STATUS_META = {
    pending: { label: '待审核', cls: 'status-pending' },
    approved: { label: '已确认', cls: 'status-approved' },
    needs_work: { label: '需再改', cls: 'status-needs_work' },
    pushed: { label: '已推送', cls: 'status-pushed' },
    unchanged: { label: '原稿', cls: 'status-unchanged' },
  };

  const CHG_LABEL = {
    keep: { text: '保留', cls: 'chg-keep' },
    add: { text: '新增', cls: 'chg-add' },
    replace: { text: '替换', cls: 'chg-replace' },
    remove: { text: '删除', cls: 'chg-remove' },
  };

  function readPref(key, fallback) {
    try {
      const v = localStorage.getItem(key);
      return v === null ? fallback : v;
    } catch {
      return fallback;
    }
  }
  function savePref(key, val) {
    try { localStorage.setItem(key, String(val)); } catch {}
  }

  const app = {
    manuscript: null,
    state: null,
    pushHistory: [],
    overleaf: {},
    activeSection: 'all',
    activeId: null,
    filter: 'all',
    lang: readPref('prs_lang', 'both'),
    view: readPref('prs_view', 'tri'), // tri | inline | stacked
    syncScroll: readPref('prs_sync_scroll', '1') !== '0',
    sidebarCollapsed: readPref('prs_sidebar_collapsed', '0') === '1',
    finalMode: { zh: 'edit', en: 'edit' }, // edit | vs-orig | vs-ai
    showStrike: false,
    showTint: true,
    cleanTex: true,
    origZhOpen: false,
    isComposingZh: false,
    search: '',
    saveTimer: null,
    pendingPatch: {},
    undoStack: { zh: {}, en: {} },
    // Current section paragraph cache for 1-click paragraph adoption
    paraCache: {
      zh: { orig: [], ai: [] },
      en: { orig: [], ai: [] },
    },
  };

  const $ = (id) => document.getElementById(id);

  function escHtml(str) {
    return String(str || '')
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;');
  }

  let toastTimer = null;
  function showToast(msg, ms = 2600) {
    const el = $('toast');
    el.textContent = msg;
    el.hidden = false;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => { el.hidden = true; }, ms);
  }

  function setSaveStatus(state, text) {
    const el = $('save-status');
    el.dataset.state = state;
    el.textContent = text;
  }

  // ---- Smart Tokenizer & Hierarchical Lossless Diff Engine ----
  function tokenize(text, isEn) {
    if (!text) return [];
    if (isEn) {
      const re = /\\(?:citep|cite|ref|emph|textbf|texttt)\{[^}]*\}|\\item\b|\\[A-Za-z]+|---|--|\s+|[A-Za-z0-9]+(?:['’\-][A-Za-z0-9]+)*|[^\sA-Za-z0-9]/g;
      return text.match(re) || [];
    }
    const re = /[A-Za-z0-9]+(?:[.,\-–—/][A-Za-z0-9]+)*|\s+|[\u4e00-\u9fff]|[^\s\u4e00-\u9fffA-Za-z0-9]/g;
    return text.match(re) || [];
  }

  function diffTokens(a, b) {
    let prefix = 0;
    const minLen = Math.min(a.length, b.length);
    while (prefix < minLen && a[prefix] === b[prefix]) prefix++;
    let suffix = 0;
    while (
      suffix < minLen - prefix &&
      a[a.length - 1 - suffix] === b[b.length - 1 - suffix]
    ) suffix++;

    const midA = a.slice(prefix, a.length - suffix);
    const midB = b.slice(prefix, b.length - suffix);
    const n = midA.length;
    const m = midB.length;

    const ops = [];
    if (prefix > 0) ops.push({ type: 'eq', text: a.slice(0, prefix).join('') });

    if (n === 0 && m === 0) {
      // identical
    } else if (n === 0) {
      ops.push({ type: 'add', text: midB.join('') });
    } else if (m === 0) {
      ops.push({ type: 'del', text: midA.join('') });
    } else if (n * m > 350000) {
      ops.push({ type: 'del', text: midA.join('') });
      ops.push({ type: 'add', text: midB.join('') });
    } else {
      const stride = m + 1;
      const dp = new Uint16Array((n + 1) * stride);
      for (let i = n - 1; i >= 0; i--) {
        const ai = midA[i];
        const row = i * stride;
        const nextRow = (i + 1) * stride;
        for (let j = m - 1; j >= 0; j--) {
          if (ai === midB[j]) {
            dp[row + j] = dp[nextRow + j + 1] + 1;
          } else {
            const down = dp[nextRow + j];
            const right = dp[row + j + 1];
            dp[row + j] = down >= right ? down : right;
          }
        }
      }
      let i = 0, j = 0;
      const raw = [];
      while (i < n && j < m) {
        if (midA[i] === midB[j]) {
          raw.push({ type: 'eq', token: midA[i] });
          i++; j++;
        } else if (dp[(i + 1) * stride + j] >= dp[i * stride + j + 1]) {
          raw.push({ type: 'del', token: midA[i] });
          i++;
        } else {
          raw.push({ type: 'add', token: midB[j] });
          j++;
        }
      }
      while (i < n) raw.push({ type: 'del', token: midA[i++] });
      while (j < m) raw.push({ type: 'add', token: midB[j++] });

      for (const r of raw) {
        const prev = ops[ops.length - 1];
        if (prev && prev.type === r.type) prev.text += r.token;
        else ops.push({ type: r.type, text: r.token });
      }
    }

    if (suffix > 0) ops.push({ type: 'eq', text: a.slice(a.length - suffix).join('') });

    // Lossless polish: keep sandwiched punctuation intact on both sides
    const polished = [];
    for (let k = 0; k < ops.length; k++) {
      const cur = ops[k];
      if (
        cur.type === 'eq' &&
        cur.text.length <= 2 &&
        /^[\s,，、；;:：]+$/.test(cur.text) &&
        k > 0 && k < ops.length - 1 &&
        ops[k - 1].type === 'del' && ops[k + 1].type === 'add'
      ) {
        polished[polished.length - 1].text += cur.text;
        polished.push({ type: 'add', text: cur.text });
        continue;
      }
      const prev = polished[polished.length - 1];
      if (prev && prev.type === cur.type) prev.text += cur.text;
      else polished.push({ type: cur.type, text: cur.text });
    }
    return polished;
  }

  function splitPreservingSep(text, sepRe) {
    if (!text) return [];
    const parts = text.split(sepRe);
    const out = [];
    for (let i = 0; i < parts.length; i++) {
      if (parts[i] !== '') out.push(parts[i]);
    }
    return out;
  }

  function blockTokenSet(block, isEn) {
    const toks = tokenize(block, isEn);
    const s = new Set();
    for (let i = 0; i < toks.length; i++) {
      const t = toks[i].trim();
      if (t) s.add(t);
    }
    return s;
  }

  function blockSim(a, setA, b, setB) {
    if (a === b) return 1.5;
    const wsA = /^\s+$/.test(a);
    const wsB = /^\s+$/.test(b);
    if (wsA && wsB) return 1.0;
    if (wsA || wsB) return 0.0;
    if (setA.size === 0 || setB.size === 0) return 0.0;
    let inter = 0;
    const [small, big] = setA.size <= setB.size ? [setA, setB] : [setB, setA];
    for (const tok of small) {
      if (big.has(tok)) inter++;
    }
    return (2 * inter) / (setA.size + setB.size);
  }

  function alignBlocksAndDiff(blocksA, blocksB, isEn, subDiffFn) {
    const P = blocksA.length;
    const Q = blocksB.length;
    if (P === 0) return blocksB.length ? [{ type: 'add', text: blocksB.join('') }] : [];
    if (Q === 0) return [{ type: 'del', text: blocksA.join('') }];

    const setsA = blocksA.map((b) => blockTokenSet(b, isEn));
    const setsB = blocksB.map((b) => blockTokenSet(b, isEn));

    const stride = Q + 1;
    const dp = new Float32Array((P + 1) * stride);
    const choice = new Uint8Array((P + 1) * stride);

    for (let i = P - 1; i >= 0; i--) {
      const row = i * stride;
      const nextRow = (i + 1) * stride;
      for (let j = Q - 1; j >= 0; j--) {
        let best = dp[nextRow + j];
        let ch = 2;
        if (dp[row + j + 1] > best) {
          best = dp[row + j + 1];
          ch = 3;
        }
        const sim = blockSim(blocksA[i], setsA[i], blocksB[j], setsB[j]);
        if (sim >= 0.22) {
          const cand = sim + dp[nextRow + j + 1];
          if (cand > best) {
            best = cand;
            ch = 1;
          }
        }
        dp[row + j] = best;
        choice[row + j] = ch;
      }
    }

    const ops = [];
    const pushOp = (type, text) => {
      if (!text) return;
      const prev = ops[ops.length - 1];
      if (prev && prev.type === type) prev.text += text;
      else ops.push({ type, text });
    };

    let i = 0, j = 0;
    while (i < P && j < Q) {
      const ch = choice[i * stride + j];
      if (ch === 1) {
        if (blocksA[i] === blocksB[j]) {
          pushOp('eq', blocksA[i]);
        } else {
          const sub = subDiffFn(blocksA[i], blocksB[j]);
          for (const op of sub) pushOp(op.type, op.text);
        }
        i++; j++;
      } else if (ch === 2) {
        pushOp('del', blocksA[i++]);
      } else {
        pushOp('add', blocksB[j++]);
      }
    }
    while (i < P) pushOp('del', blocksA[i++]);
    while (j < Q) pushOp('add', blocksB[j++]);
    return ops;
  }

  function diffText(orig, rev, isEn) {
    if (orig === rev) return orig ? [{ type: 'eq', text: orig }] : [];
    const tokA = tokenize(orig, isEn);
    const tokB = tokenize(rev, isEn);
    if (tokA.length * tokB.length <= 320000) {
      return diffTokens(tokA, tokB);
    }

    const diffLineLevel = (aStr, bStr) => {
      if (aStr === bStr) return aStr ? [{ type: 'eq', text: aStr }] : [];
      const tA = tokenize(aStr, isEn);
      const tB = tokenize(bStr, isEn);
      if (tA.length * tB.length <= 320000) return diffTokens(tA, tB);
      const linesA = splitPreservingSep(aStr, /(\n)/);
      const linesB = splitPreservingSep(bStr, /(\n)/);
      if (linesA.length * linesB.length <= 200000 && (linesA.length > 1 || linesB.length > 1)) {
        return alignBlocksAndDiff(linesA, linesB, isEn, (la, lb) => diffTokens(tokenize(la, isEn), tokenize(lb, isEn)));
      }
      return diffTokens(tA, tB);
    };

    const parasA = splitPreservingSep(orig, /(\n\s*\n)/);
    const parasB = splitPreservingSep(rev, /(\n\s*\n)/);
    if (parasA.length > 1 || parasB.length > 1) {
      return alignBlocksAndDiff(parasA, parasB, isEn, diffLineLevel);
    }
    return diffLineLevel(orig, rev);
  }

  function formatFragment(text, isEn) {
    if (!isEn || !app.cleanTex) return escHtml(text);
    const parts = [];
    const re = /\\(?:citep|cite|citeyearpar)\{([^}]*)\}|\\ref\{([^}]*)\}|\\item\b|---|--|~/g;
    let last = 0;
    let m;
    while ((m = re.exec(text)) !== null) {
      if (m.index > last) parts.push(escHtml(text.slice(last, m.index)));
      if (m[1] !== undefined) {
        const keys = m[1].split(',').map((s) => s.trim()).filter(Boolean);
        const label = keys.length === 1 ? keys[0].replace(/\d{4}.*$/, '') : `${keys.length} refs`;
        parts.push(`<span class="cite-pill" title="${escHtml(m[0])}">[${escHtml(label)}]</span>`);
      } else if (m[2] !== undefined) {
        parts.push(`<span class="cite-pill" title="${escHtml('\\ref{' + m[2] + '}')}">§${escHtml(m[2])}</span>`);
      } else if (m[0] === '\\item') {
        parts.push('•');
      } else if (m[0] === '---') {
        parts.push('—');
      } else if (m[0] === '--') {
        parts.push('–');
      } else if (m[0] === '~') {
        parts.push(' ');
      }
      last = re.lastIndex;
    }
    if (last < text.length) parts.push(escHtml(text.slice(last)));
    return parts.join('');
  }

  function renderDiffViews(orig, rev, isEn) {
    const ops = diffText(orig, rev, isEn);
    let origHtml = '';
    let revHtml = '';
    let inlineHtml = '';
    let delChars = 0;
    let addChars = 0;

    for (const op of ops) {
      const f = formatFragment(op.text, isEn);
      if (op.type === 'eq') {
        origHtml += f;
        revHtml += f;
        inlineHtml += f;
      } else if (op.type === 'del') {
        delChars += op.text.trim().length;
        const wrapped = `<span class="diff-del">${f}</span>`;
        origHtml += wrapped;
        inlineHtml += wrapped;
      } else if (op.type === 'add') {
        addChars += op.text.trim().length;
        const wrapped = `<strong class="diff-add">${f}</strong>`;
        revHtml += wrapped;
        inlineHtml += wrapped;
      }
    }
    return { ops, origHtml, revHtml, inlineHtml, delChars, addChars, identical: delChars === 0 && addChars === 0 };
  }

  function splitParagraphs(text) {
    return String(text || '').replace(/\r\n/g, '\n').split(/\n\s*\n/);
  }

  function buildParagraphBlocksHtml(ops, side, isEn, langKey) {
    // side: 'orig' (eq + del) | 'ai' (eq + add) | 'inline' (eq + del + add)
    const paras = [''];
    for (const op of ops) {
      if (side === 'orig' && op.type === 'add') continue;
      if (side === 'ai' && op.type === 'del') continue;
      const chunks = op.text.split(/\n\s*\n/);
      for (let c = 0; c < chunks.length; c++) {
        if (c > 0) paras.push('');
        const chunk = chunks[c];
        if (!chunk) continue;
        const f = formatFragment(chunk, isEn);
        if (op.type === 'del') {
          paras[paras.length - 1] += `<span class="diff-del">${f}</span>`;
        } else if (op.type === 'add') {
          paras[paras.length - 1] += `<strong class="diff-add">${f}</strong>`;
        } else {
          paras[paras.length - 1] += f;
        }
      }
    }

    if (side === 'inline') {
      return paras.map((html, idx) =>
        `<div class="para-block is-inline-block" data-para-idx="${idx}"><div class="para-text">${html || '&nbsp;'}</div></div>`
      ).join('');
    }

    return paras.map((html, idx) =>
      `<div class="para-block" data-para-idx="${idx}" data-para-lang="${langKey}" data-para-side="${side}"><button type="button" class="para-adopt-btn" data-adopt-lang="${langKey}" data-adopt-side="${side}" data-para-idx="${idx}" title="将这一段采用到右侧「最终定稿」（支持撤销）">采用此段 →</button><div class="para-text">${html || '&nbsp;'}</div></div>`
    ).join('');
  }

  // ---- Data helpers ----
  function getItem(id) {
    return (app.manuscript?.items || []).find((x) => x.id === id) || null;
  }

  function getItemState(id) {
    const it = getItem(id);
    const rec = app.state?.items?.[id] || {};
    return {
      status: rec.status || (it?.hasProposal ? 'pending' : 'unchanged'),
      orig_zh: rec.orig_zh || '',
      rev_zh: rec.rev_zh !== undefined ? rec.rev_zh : (it?.rev_zh || ''),
      rev_en: rec.rev_en !== undefined ? rec.rev_en : (it?.rev_en || ''),
      zhNeedsEnSync: Boolean(rec.zhNeedsEnSync),
      zhEditedAt: rec.zhEditedAt || '',
      enSyncedAt: rec.enSyncedAt || '',
      ownerNote: rec.ownerNote || '',
      pushedEn: rec.pushedEn || '',
      pushedAt: rec.pushedAt || '',
    };
  }

  function getEffectiveOrigZh(item) {
    const rec = app.state?.items?.[item.id] || {};
    return (rec.orig_zh && rec.orig_zh.trim()) ? rec.orig_zh : (item.orig_zh || '');
  }

  function countTextUnits(text, isEn) {
    const s = String(text || '').trim();
    if (!s) return isEn ? '0 words' : '0 字';
    if (isEn) {
      const words = s.split(/\s+/).filter(Boolean).length;
      return `${words} words`;
    }
    const chars = s.replace(/\s+/g, '').length;
    return `${chars} 字`;
  }

  function autoResize(ta) {
    if (!ta) return;
    if (app.view !== 'stacked' && ta.classList.contains('tri-textarea')) {
      ta.style.height = '';
      return;
    }
    ta.style.height = 'auto';
    ta.style.height = `${Math.max(140, ta.scrollHeight + 8)}px`;
  }

  function hasEffectiveChange(item) {
    const st = getItemState(item.id);
    const origZh = getEffectiveOrigZh(item);
    return (
      st.rev_en.trim() !== item.orig_en.trim() ||
      st.rev_zh.trim() !== origZh.trim()
    );
  }

  function isPushCandidate(item) {
    const st = getItemState(item.id);
    const changedFromOrig = st.rev_en.trim() !== item.orig_en.trim();
    if (!changedFromOrig) return false;
    if (st.status === 'approved') return true;
    if (st.status === 'pushed' && st.pushedEn.trim() !== st.rev_en.trim()) return true;
    return false;
  }

  function getVisibleItems() {
    const q = app.search.trim().toLowerCase();
    return (app.manuscript?.items || []).filter((it) => {
      if (app.activeSection !== 'all' && it.section !== app.activeSection) return false;
      const st = getItemState(it.id);
      if (app.filter === 'pending' && st.status !== 'pending' && st.status !== 'needs_work') return false;
      if (app.filter === 'approved' && st.status !== 'approved') return false;
      if (app.filter === 'pushed' && st.status !== 'pushed') return false;
      if (q) {
        const hay = `${it.code} ${it.title} ${it.orig_zh} ${it.rev_zh} ${st.rev_zh} ${it.orig_en} ${st.rev_en} ${st.ownerNote}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
  }

  // ---- Undo Stack for Bulk/Paragraph Adoptions ----
  function pushUndo(langKey, id, prevText) {
    const map = app.undoStack[langKey];
    const stack = map[id] || (map[id] = []);
    if (stack.length && stack[stack.length - 1] === prevText) return;
    stack.push(prevText);
    if (stack.length > 25) stack.shift();
  }

  function popUndo(langKey, id) {
    const stack = app.undoStack[langKey]?.[id];
    if (!stack || !stack.length) return null;
    return stack.pop();
  }

  function hasUndo(langKey, id) {
    return Boolean(app.undoStack[langKey]?.[id]?.length);
  }

  // ---- Debounced Server Persistence ----
  function queueSave(id, patch) {
    const cur = app.state.items[id] || (app.state.items[id] = getItemState(id));
    Object.assign(cur, patch);
    app.pendingPatch[id] = Object.assign(app.pendingPatch[id] || {}, patch);
    setSaveStatus('busy', '正在保存…');
    clearTimeout(app.saveTimer);
    app.saveTimer = setTimeout(flushSave, 450);
  }

  async function flushSave() {
    const items = app.pendingPatch;
    if (!Object.keys(items).length) return;
    app.pendingPatch = {};
    try {
      const res = await fetch('/api/state', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ items }),
      });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      setSaveStatus('ok', '已自动保存');
    } catch (err) {
      app.pendingPatch = Object.assign(items, app.pendingPatch);
      setSaveStatus('error', '保存重试中…');
      console.error('Save failed:', err);
    }
  }

  // ---- Rendering ----
  function renderStats() {
    const items = app.manuscript?.items || [];
    const proposed = items.filter((it) => it.hasProposal || hasEffectiveChange(it));
    const approved = proposed.filter((it) => {
      const s = getItemState(it.id).status;
      return s === 'approved' || s === 'pushed';
    });
    const pushed = items.filter((it) => getItemState(it.id).status === 'pushed');
    const readyToPush = items.filter(isPushCandidate);
    const needSync = items.filter((it) => getItemState(it.id).zhNeedsEnSync);

    $('stat-approved').textContent = approved.length;
    $('stat-proposed').textContent = proposed.length;
    $('stat-pushed').textContent = pushed.length;
    const pct = proposed.length ? Math.round((approved.length / proposed.length) * 100) : 0;
    $('progress-fill').style.width = `${pct}%`;

    $('zh-sync-badge').textContent = needSync.length;
    $('btn-zh-sync-list').hidden = needSync.length === 0;

    $('push-count-badge').textContent = readyToPush.length;
    $('btn-push').title = readyToPush.length
      ? `将 ${readyToPush.length} 处已确认定稿一键推送至 Overleaf 并编译`
      : '请先对需要修改的章节点击「确认修改」';
  }

  function renderSections() {
    const nav = $('section-nav');
    const allItems = app.manuscript?.items || [];
    const tabs = [
      { id: 'all', label: '全部章节' },
      ...(app.manuscript?.sections || []).map((s) => ({
        id: s.id,
        label: s.code === 'ABS' ? 'Abstract' : `${s.code}. ${s.title}`,
      })),
    ];

    nav.innerHTML = tabs.map((t) => {
      const subset = t.id === 'all' ? allItems : allItems.filter((x) => x.section === t.id);
      const pending = subset.filter((x) => {
        const s = getItemState(x.id).status;
        return (x.hasProposal || hasEffectiveChange(x)) && (s === 'pending' || s === 'needs_work');
      }).length;
      const modified = subset.filter((x) => x.hasProposal || hasEffectiveChange(x)).length;
      const badge = pending > 0
        ? `<span class="sec-count has-pending">${pending} 待审</span>`
        : modified > 0
          ? `<span class="sec-count">${modified} 改</span>`
          : `<span class="sec-count">${subset.length}</span>`;
      return `<button class="sec-tab" role="tab" data-sec="${escHtml(t.id)}" aria-selected="${app.activeSection === t.id}">${escHtml(t.label)}${badge}</button>`;
    }).join('');
  }

  function renderOutline() {
    const list = $('outline-list');
    const visible = getVisibleItems();
    $('list-count').textContent = `${visible.length} 节`;

    if (!visible.length) {
      list.innerHTML = `<div class="unchanged-banner">当前筛选条件下暂无条目。可切换顶部章节或点击「全文」。</div>`;
      return;
    }

    if (!visible.some((x) => x.id === app.activeId)) {
      app.activeId = visible[0].id;
    }

    list.innerHTML = visible.map((it) => {
      const st = getItemState(it.id);
      const meta = STATUS_META[st.status] || STATUS_META.unchanged;
      const dirtyAfterPush = st.status === 'pushed' && st.pushedEn.trim() !== st.rev_en.trim();
      const pillLabel = dirtyAfterPush ? '有新改待推' : meta.label;
      const pillCls = dirtyAfterPush ? 'status-approved' : meta.cls;
      const previewText = app.lang === 'en' ? st.rev_en : st.rev_zh;
      const syncFlag = st.zhNeedsEnSync
        ? `<div class="oi-sync-flag">译 · 中文定稿已微调待同步英文</div>`
        : '';
      const noteFlag = st.ownerNote.trim()
        ? `<div class="oi-note-flag">批注：${escHtml(st.ownerNote.trim().slice(0, 36))}</div>`
        : '';
      return `
        <button class="outline-item ${it.id === app.activeId ? 'is-selected' : ''}" data-id="${escHtml(it.id)}">
          <div class="oi-top">
            <span class="oi-code-group">
              <span class="oi-code">${escHtml(it.code)}</span>
              <span class="oi-line">${escHtml(it.lineRange || '')}</span>
            </span>
            <span class="status-pill ${pillCls}">${escHtml(pillLabel)}</span>
          </div>
          <div class="oi-title">${escHtml(it.title)}</div>
          <div class="oi-preview">${escHtml(previewText.replace(/\s+/g, ' ').slice(0, 88))}</div>
          ${syncFlag}
          ${noteFlag}
        </button>
      `;
    }).join('');
  }

  function renderFinalPaneState(it, langKey) {
    const isEn = langKey === 'en';
    const st = getItemState(it.id);
    const origText = isEn ? it.orig_en : getEffectiveOrigZh(it);
    const aiText = isEn ? it.rev_en : it.rev_zh;
    const finalText = isEn ? st.rev_en : st.rev_zh;
    const mode = app.finalMode[langKey];

    // Update origin pill & char/word count
    const originPill = $(`${langKey}-final-origin`);
    if (finalText.trim() === origText.trim()) {
      originPill.textContent = '同原稿';
      originPill.className = 'origin-pill is-orig';
    } else if (finalText.trim() === aiText.trim()) {
      originPill.textContent = '同 AI 稿';
      originPill.className = 'origin-pill is-ai';
    } else {
      originPill.textContent = '已自定稿';
      originPill.className = 'origin-pill is-custom';
    }

    $(`${langKey}-final-count`).textContent = countTextUnits(finalText, isEn);
    $(`btn-${langKey}-undo`).hidden = !hasUndo(langKey, it.id);

    // Update mini-seg active button
    updateSegment($(`${langKey}-final-mode`), 'fmode', mode);

    const ta = $(`${langKey}-inline-editor`);
    const diffEl = $(`${langKey}-final-diff`);
    if (isEn) {
      ta.classList.toggle('raw-tex-area', !app.cleanTex);
      diffEl.classList.toggle('raw-tex', !app.cleanTex);
    }

    if (mode === 'edit') {
      ta.hidden = false;
      diffEl.hidden = true;
      autoResize(ta);
    } else {
      ta.hidden = true;
      diffEl.hidden = false;
      const baseRef = mode === 'vs-orig' ? origText : aiText;
      const baseLabel = mode === 'vs-orig' ? '原稿' : 'AI 拟改';
      const d = renderDiffViews(baseRef, finalText, isEn);
      if (d.identical) {
        diffEl.innerHTML = `<div class="unchanged-banner">当前最终定稿与「${baseLabel}」完全一致。点击上方「编辑」即可直接打磨内容。</div>`;
      } else {
        diffEl.innerHTML = `
          <div class="final-diff-meta">
            <span>定稿对比${baseLabel}：</span>
            <span class="stat-red">删改 ${d.delChars}</span>
            <span>·</span>
            <span class="stat-bold">新写 ${d.addChars}</span>
          </div>
          <div class="final-diff-body">${d.inlineHtml}</div>
        `;
      }
    }

    if (!isEn) {
      $('zh-sync-pill').hidden = !st.zhNeedsEnSync;
      $('btn-mark-en-synced').hidden = !st.zhNeedsEnSync;
    }
  }

  function renderReferencePanes(it, langKey) {
    const isEn = langKey === 'en';
    const origText = isEn ? it.orig_en : getEffectiveOrigZh(it);
    const aiText = isEn ? it.rev_en : it.rev_zh;

    app.paraCache[langKey] = {
      orig: splitParagraphs(origText),
      ai: splitParagraphs(aiText),
    };

    const d = renderDiffViews(origText, aiText, isEn);
    const statsEl = $(`${langKey}-diff-stats`);
    if (d.identical) {
      statsEl.innerHTML = `<span>AI 拟改与原稿一致</span>`;
    } else {
      statsEl.innerHTML = `<span>AI 改动：</span><span class="stat-red">标红 ${d.delChars}</span><span>·</span><span class="stat-bold">加粗 ${d.addChars}</span>`;
    }

    const origEl = $(`${langKey}-pane-orig`);
    const aiEl = $(`${langKey}-pane-ai`);
    if (isEn) {
      origEl.classList.toggle('raw-tex', !app.cleanTex);
      aiEl.classList.toggle('raw-tex', !app.cleanTex);
    }

    if (app.view === 'inline') {
      $(`${langKey}-ai-pane-name`).textContent = isEn ? '①+② 行内对照（原稿 / AI）' : '①+② 行内对照（原稿 / AI）';
      $(`${langKey}-ai-pane-sub`).textContent = '红删 / 粗增';
      aiEl.innerHTML = buildParagraphBlocksHtml(d.ops, 'inline', isEn, langKey);
    } else {
      $(`${langKey}-ai-pane-name`).textContent = '② AI 拟改';
      $(`${langKey}-ai-pane-sub`).textContent = '新改处加粗';
      origEl.innerHTML = buildParagraphBlocksHtml(d.ops, 'orig', isEn, langKey);
      aiEl.innerHTML = buildParagraphBlocksHtml(d.ops, 'ai', isEn, langKey);
    }
  }

  function applyLayoutState() {
    const ws = $('workspace');
    ws.classList.toggle('sidebar-collapsed', app.sidebarCollapsed);
    $('sidebar-toggle-label').textContent = app.sidebarCollapsed ? '展开目录' : '收起目录';

    $('zh-tri-stage').dataset.view = app.view;
    $('en-tri-stage').dataset.view = app.view;

    const singleLang = app.lang !== 'both';
    $('zh-tri-stage').classList.toggle('is-single-lang', singleLang);
    $('en-tri-stage').classList.toggle('is-single-lang', singleLang);

    $('btn-jump-en').hidden = app.lang !== 'both';
    $('btn-jump-zh').hidden = app.lang !== 'both';

    updateSegment($('view-segment'), 'view', app.view);
    updateSegment($('ins-lang-segment'), 'lang', app.lang);
    $('tog-sync-scroll').setAttribute('aria-pressed', String(app.syncScroll));
    $('tog-sync-scroll').disabled = app.view === 'stacked';
  }

  function renderInspector() {
    const it = getItem(app.activeId);
    if (!it) return;
    const st = getItemState(it.id);
    const origZh = getEffectiveOrigZh(it);
    const secObj = (app.manuscript.sections || []).find((s) => s.id === it.section);

    applyLayoutState();

    $('ins-section').textContent = secObj
      ? (secObj.code === 'ABS' ? 'Abstract' : `${secObj.code}. ${secObj.title}`)
      : it.section;
    $('ins-code').textContent = it.code;
    $('ins-line').textContent = it.lineRange || '';
    $('ins-title').textContent = it.title;

    const anchorMap = app.state.anchorStatus || {};
    const anchorPill = $('ins-anchor-pill');
    const aStat = anchorMap[it.id];
    if (aStat === 'ready' || aStat === 'ready_repush') {
      anchorPill.hidden = false;
      anchorPill.className = 'anchor-pill ok';
      anchorPill.textContent = 'Overleaf 锚点已对齐 ✓';
    } else if (aStat === 'already_applied') {
      anchorPill.hidden = false;
      anchorPill.className = 'anchor-pill ok';
      anchorPill.textContent = '已在 Overleaf 生效 ✓';
    } else if (aStat === 'drifted') {
      anchorPill.hidden = false;
      anchorPill.className = 'anchor-pill warn';
      anchorPill.textContent = 'Overleaf 原文已变动';
    } else {
      anchorPill.hidden = true;
    }

    $('btn-mark-approved').setAttribute('aria-pressed', String(st.status === 'approved' || st.status === 'pushed'));
    $('btn-mark-approved').querySelector('span').textContent =
      st.status === 'pushed' && st.pushedEn.trim() === st.rev_en.trim() ? '已推送至 Overleaf' : '确认修改';
    $('btn-mark-rework').setAttribute('aria-pressed', String(st.status === 'needs_work'));
    $('btn-mark-keep').setAttribute('aria-pressed', String(st.status === 'unchanged'));

    const canvas = $('diff-canvas');
    canvas.classList.toggle('show-strike', app.showStrike);
    canvas.classList.toggle('no-tint', !app.showTint);

    const showZh = app.lang === 'both' || app.lang === 'zh';
    const showEn = app.lang === 'both' || app.lang === 'en';
    $('zh-studio').hidden = !showZh;
    $('en-studio').hidden = !showEn;

    $('orig-zh-editor-wrap').hidden = !app.origZhOpen;
    $('btn-toggle-orig-zh').setAttribute('aria-pressed', String(app.origZhOpen));
    const origTa = $('orig-zh-editor');
    if (document.activeElement !== origTa && origTa.value !== origZh) {
      origTa.value = origZh;
    }
    if (app.origZhOpen) autoResize(origTa);

    const zhTa = $('zh-inline-editor');
    if (document.activeElement !== zhTa && zhTa.value !== st.rev_zh) {
      zhTa.value = st.rev_zh;
    }
    if (showZh) {
      renderReferencePanes(it, 'zh');
      renderFinalPaneState(it, 'zh');
    }

    const enTa = $('en-inline-editor');
    if (document.activeElement !== enTa && enTa.value !== st.rev_en) {
      enTa.value = st.rev_en;
    }
    if (showEn) {
      renderReferencePanes(it, 'en');
      renderFinalPaneState(it, 'en');
    }

    const chgList = $('change-list');
    const changes = it.changes || [];
    if (changes.length) {
      chgList.innerHTML = changes.map((c) => {
        const m = CHG_LABEL[c.type] || CHG_LABEL.keep;
        return `<li><span class="chg-tag ${m.cls}">${m.text}</span><span>${escHtml(c.text)}</span></li>`;
      }).join('');
    } else {
      chgList.innerHTML = `<li><span class="chg-tag chg-keep">原稿</span><span>本节已载入原稿与 AI 拟改，可直接在右栏打磨您的最终定稿。</span></li>`;
    }
    const ev = $('evidence-box');
    if (it.evidenceNote) {
      ev.hidden = false;
      ev.textContent = `核验依据：${it.evidenceNote}`;
    } else {
      ev.hidden = true;
    }

    if (document.activeElement !== $('owner-note') && $('owner-note').value !== st.ownerNote) {
      $('owner-note').value = st.ownerNote;
    }
    $('note-saved').textContent = st.ownerNote.trim() ? '已记录' : '';

    const visible = getVisibleItems();
    const idx = visible.findIndex((x) => x.id === it.id);
    $('btn-prev').disabled = idx <= 0;
    $('btn-next').disabled = idx < 0 || idx >= visible.length - 1;
  }

  function renderAll() {
    renderStats();
    renderSections();
    renderOutline();
    renderInspector();
  }

  // ---- Final Draft Mutations (Full Adopt / Paragraph Adopt / Undo / Direct Edit) ----
  function flashFinalPane(langKey) {
    const wrap = $(`${langKey}-pane-final-wrap`);
    wrap.classList.remove('just-adopted');
    void wrap.offsetWidth;
    wrap.classList.add('just-adopted');
    setTimeout(() => wrap.classList.remove('just-adopted'), 650);
  }

  function applyFinalDraft(langKey, newText, toastMsg, recordUndo = true) {
    const it = getItem(app.activeId);
    if (!it) return;
    const isEn = langKey === 'en';
    const st = getItemState(it.id);
    const curText = isEn ? st.rev_en : st.rev_zh;

    if (recordUndo && curText !== newText) {
      pushUndo(langKey, it.id, curText);
    }

    const ta = $(`${langKey}-inline-editor`);
    ta.value = newText;

    if (isEn) {
      const nextStatus = st.status === 'unchanged' && newText.trim() !== it.orig_en.trim() ? 'pending' : st.status;
      queueSave(it.id, {
        rev_en: newText,
        zhNeedsEnSync: false,
        enSyncedAt: new Date().toISOString(),
        status: nextStatus,
      });
    } else {
      const origZh = getEffectiveOrigZh(it);
      const matchesAi = newText.trim() === it.rev_zh.trim();
      const matchesOrig = newText.trim() === origZh.trim();
      const needsSync = !matchesAi && !(matchesOrig && st.rev_en.trim() === it.orig_en.trim());
      const nextStatus = matchesOrig && st.rev_en.trim() === it.orig_en.trim()
        ? 'unchanged'
        : (st.status === 'unchanged' ? 'pending' : st.status);
      queueSave(it.id, {
        rev_zh: newText,
        zhNeedsEnSync: needsSync,
        zhEditedAt: new Date().toISOString(),
        status: nextStatus,
      });
    }

    renderFinalPaneState(it, langKey);
    renderStats();
    renderOutline();
    flashFinalPane(langKey);
    if (toastMsg) showToast(toastMsg);
  }

  function adoptParagraph(langKey, side, paraIdx) {
    const it = getItem(app.activeId);
    if (!it) return;
    const isEn = langKey === 'en';
    const srcParas = app.paraCache[langKey]?.[side] || [];
    const chosen = srcParas[paraIdx];
    if (chosen === undefined) return;

    const st = getItemState(it.id);
    const curFinal = isEn ? st.rev_en : st.rev_zh;
    const finalParas = splitParagraphs(curFinal);

    let targetIdx = paraIdx;
    if (finalParas.length === srcParas.length) {
      finalParas[paraIdx] = chosen;
    } else {
      // Find best matching paragraph by token similarity, else fallback to bounded index
      const peerSide = side === 'orig' ? 'ai' : 'orig';
      const peerText = (app.paraCache[langKey]?.[peerSide] || [])[paraIdx] || chosen;
      const chosenSet = blockTokenSet(chosen, isEn);
      const peerSet = blockTokenSet(peerText, isEn);
      let bestIdx = -1;
      let bestScore = 0.22;
      for (let i = 0; i < finalParas.length; i++) {
        const fs = blockTokenSet(finalParas[i], isEn);
        const sc = Math.max(blockSim(chosen, chosenSet, finalParas[i], fs), blockSim(peerText, peerSet, finalParas[i], fs));
        if (sc > bestScore) {
          bestScore = sc;
          bestIdx = i;
        }
      }
      if (bestIdx >= 0) {
        finalParas[bestIdx] = chosen;
        targetIdx = bestIdx;
      } else {
        targetIdx = Math.min(paraIdx, finalParas.length);
        finalParas.splice(targetIdx, 0, chosen);
      }
    }

    const joined = finalParas.join('\n\n');
    const srcLabel = side === 'orig' ? '原稿' : 'AI 拟改';
    // Switch Pane 3 to edit mode if it was in diff mode so user sees their edit immediately
    if (app.finalMode[langKey] !== 'edit') {
      app.finalMode[langKey] = 'edit';
    }
    applyFinalDraft(langKey, joined, `已将「${srcLabel}」第 ${paraIdx + 1} 段采用至最终定稿（可点「撤销」还原）`);
  }

  // ---- Proportional Synchronized Scrolling Across the 3 Panes ----
  function wireSyncScroll(langKey) {
    const origBox = $(`${langKey}-scroll-orig`);
    const aiBox = $(`${langKey}-scroll-ai`);
    const finalTa = $(`${langKey}-inline-editor`);
    const finalDiff = $(`${langKey}-final-diff`);
    const finalWrap = $(`${langKey}-scroll-final`);

    let activeLeader = null;
    let releaseTimer = null;

    function getFinalScroller() {
      return app.finalMode[langKey] === 'edit' ? finalTa : finalWrap;
    }

    function syncFrom(sourceEl) {
      if (!app.syncScroll || app.view === 'stacked') return;
      if (activeLeader && activeLeader !== sourceEl) return;
      activeLeader = sourceEl;
      clearTimeout(releaseTimer);
      releaseTimer = setTimeout(() => { activeLeader = null; }, 80);

      const maxSrc = sourceEl.scrollHeight - sourceEl.clientHeight;
      if (maxSrc <= 0) return;
      const ratio = sourceEl.scrollTop / maxSrc;

      const targets = [origBox, aiBox, getFinalScroller()];
      for (const el of targets) {
        if (!el || el === sourceEl || el.hidden) continue;
        // Do not hijack scroll of textarea while user is actively typing in it
        if (el === finalTa && document.activeElement === finalTa && sourceEl !== finalTa) continue;
        const maxT = el.scrollHeight - el.clientHeight;
        if (maxT > 0) {
          el.scrollTop = Math.round(ratio * maxT);
        }
      }
    }

    [origBox, aiBox, finalTa, finalWrap].forEach((el) => {
      el.addEventListener('scroll', () => syncFrom(el), { passive: true });
    });
  }

  // ---- Peer Paragraph Hover Highlighting Between Pane 1 and Pane 2 ----
  function wirePeerHover(stageId) {
    const stage = $(stageId);
    let lastIdx = null;
    stage.addEventListener('mouseover', (e) => {
      const blk = e.target.closest('.para-block[data-para-side]');
      const idx = blk ? blk.dataset.paraIdx : null;
      if (idx === lastIdx) return;
      if (lastIdx !== null) {
        stage.querySelectorAll(`.para-block.is-peer-hover`).forEach((el) => el.classList.remove('is-peer-hover'));
      }
      lastIdx = idx;
      if (idx !== null) {
        stage.querySelectorAll(`.para-block[data-para-idx="${idx}"]`).forEach((el) => el.classList.add('is-peer-hover'));
      }
    });
    stage.addEventListener('mouseleave', () => {
      lastIdx = null;
      stage.querySelectorAll('.para-block.is-peer-hover').forEach((el) => el.classList.remove('is-peer-hover'));
    });
  }

  // ---- Actions ----
  function setItemStatus(id, status) {
    const it = getItem(id);
    if (!it) return;
    queueSave(id, { status });
    renderAll();
    const labelMap = { approved: '已确认，加入 Overleaf 推送清单', needs_work: '已标为需再改，可在下方写批注', unchanged: '已标为暂不修改' };
    showToast(`${it.code}：${labelMap[status] || status}`);
  }

  function stepItem(delta) {
    const visible = getVisibleItems();
    const idx = visible.findIndex((x) => x.id === app.activeId);
    const next = visible[idx + delta];
    if (!next) return;
    app.activeId = next.id;
    app.origZhOpen = false;
    renderOutline();
    renderInspector();
    $('inspector-scroll').scrollTop = 0;
    ['zh-scroll-orig', 'zh-scroll-ai', 'zh-inline-editor', 'zh-scroll-final', 'en-scroll-orig', 'en-scroll-ai', 'en-inline-editor', 'en-scroll-final'].forEach((id) => {
      const el = $(id);
      if (el) el.scrollTop = 0;
    });
  }

  async function syncOverleaf() {
    if (!app.overleaf?.configured) {
      showToast('当前为本地离线模式：请参照 .env.example 配置 .overleaf.env 后重启服务即可同步 Overleaf。', 4000);
      return;
    }
    const btn = $('btn-sync');
    btn.disabled = true;
    setSaveStatus('busy', '正在同步 Overleaf…');
    try {
      const res = await fetch('/api/overleaf/sync', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' });
      const data = await res.json();
      if (!res.ok || !data.ok) throw new Error(data.error || '同步失败');
      app.state.lastSyncedAt = data.lastSyncedAt;
      app.state.anchorStatus = data.anchorStatus;
      setSaveStatus('ok', 'Overleaf 已对齐');
      const drifted = Object.values(data.anchorStatus || {}).filter((v) => v === 'drifted').length;
      showToast(
        drifted === 0
          ? `已从 Overleaf 同步 main.tex（${data.lineCount} 行），全部锚点 100% 对齐 ✓`
          : `同步完成，但有 ${drifted} 处锚点在 Overleaf 上已发生变动，请核对`,
        3600
      );
      renderInspector();
    } catch (err) {
      setSaveStatus('error', '同步失败');
      showToast(`同步失败：${err.message}`, 4000);
    } finally {
      btn.disabled = false;
    }
  }

  function openPushDialog() {
    const candidates = (app.manuscript?.items || []).filter(isPushCandidate);
    const checklist = $('push-checklist');
    $('push-step-config').hidden = false;
    $('push-step-running').hidden = true;
    $('push-step-result').hidden = true;
    $('push-dialog-actions').hidden = false;

    const now = new Date();
    const pad = (n) => String(n).padStart(2, '0');
    $('opt-version-comment').value = `Before Studio Push (${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())} ${pad(now.getHours())}:${pad(now.getMinutes())})`;

    const configured = Boolean(app.overleaf?.configured);
    if ($('push-offline-hint')) $('push-offline-hint').hidden = configured;
    if ($('opt-allow-skip-snapshot')) $('opt-allow-skip-snapshot').checked = false;
    if (!candidates.length) {
      checklist.innerHTML = `<div class="unchanged-banner">当前还没有标为「已确认修改」的章节。请先定稿并点击右上角「确认修改」，再回到这里一键推送。</div>`;
      $('push-selected-summary').textContent = '0 项待推';
      $('btn-confirm-push').disabled = true;
    } else {
      checklist.innerHTML = candidates.map((it) => {
        const st = getItemState(it.id);
        const warn = st.zhNeedsEnSync
          ? `<span class="push-warn-tag" title="您刚微调了本节中文定稿，英文 LaTeX 尚未同步更新">中文已改待译</span>`
          : '';
        return `
        <label class="push-check-row">
          <input type="checkbox" value="${escHtml(it.id)}" ${st.zhNeedsEnSync ? '' : 'checked'}>
          <span class="push-check-code">${escHtml(it.code)}</span>
          <span class="push-check-title">${escHtml(it.title)}</span>
          ${warn}
          <span class="push-check-line">${escHtml(it.lineRange)}</span>
        </label>
      `;
      }).join('');
      const checkedCount = candidates.filter((it) => !getItemState(it.id).zhNeedsEnSync).length;
      $('push-selected-summary').textContent = `已勾选 ${checkedCount} / ${candidates.length} 项`;
      $('btn-confirm-push').disabled = !configured || checkedCount === 0;
    }
    $('push-dialog').showModal();
  }

  function openZhSyncDialog() {
    const list = (app.manuscript?.items || []).filter((it) => getItemState(it.id).zhNeedsEnSync);
    const body = $('zh-sync-body');
    if (!list.length) {
      body.innerHTML = `<div class="unchanged-banner">当前没有待同步英文的中文修改项。</div>`;
    } else {
      body.innerHTML = list.map((it) => {
        const st = getItemState(it.id);
        const d = renderDiffViews(getEffectiveOrigZh(it), st.rev_zh, false);
        return `
          <div class="zh-sync-item">
            <div class="zh-sync-item-head">
              <span>${escHtml(it.code)} · ${escHtml(it.title)}</span>
              <button class="btn btn-sm btn-subtle btn-jump-item" data-jump-id="${escHtml(it.id)}">定位编辑</button>
            </div>
            <div class="zh-sync-diff-preview">${d.inlineHtml}</div>
          </div>
        `;
      }).join('');
    }
    $('zh-sync-dialog').showModal();
  }

  function updatePushSummary() {
    const boxes = [...$('push-checklist').querySelectorAll('input[type="checkbox"]')];
    const checked = boxes.filter((b) => b.checked);
    $('push-selected-summary').textContent = `已勾选 ${checked.length} / ${boxes.length} 项`;
    $('btn-confirm-push').disabled = !app.overleaf?.configured || checked.length === 0;
  }

  async function executePush() {
    await flushSave();
    const ids = [...$('push-checklist').querySelectorAll('input[type="checkbox"]:checked')].map((b) => b.value);
    if (!ids.length) return;
    const trackChanges = $('opt-track-changes').checked;
    const allowSkipSnapshot = Boolean($('opt-allow-skip-snapshot')?.checked);
    const versionComment = $('opt-version-comment').value.trim();

    $('push-step-config').hidden = true;
    $('push-step-running').hidden = false;
    $('push-step-result').hidden = true;
    $('push-dialog-actions').hidden = true;
    $('running-title').textContent = `正在推送 ${ids.length} 节定稿并触发 Overleaf 在线编译…`;

    try {
      const res = await fetch('/api/overleaf/push', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ itemIds: ids, trackChanges, versionComment, allowSkipSnapshot }),
      });
      const data = await res.json();
      if (!res.ok || !data.ok) throw new Error(data.error || '推送失败');

      app.state = data.state;
      app.pushHistory = data.pushHistory || app.pushHistory;
      if (data.compile?.hasCachedPdf) app.overleaf.hasCachedPdf = true;
      renderAll();

      const c = data.compile || {};
      const ok = c.status === 'success';
      const bannerCls = ok ? 'ok' : 'err';
      const summaryLine = ok
        ? `推送成功并完成云端编译：写入 ${data.appliedCount} 节修改（${(data.appliedCodes || []).join('、') || '已与最新一致'}）· 输出 ${c.pages ?? '?'} 页 · ${c.errorCount} 报错 · ${c.warningCount} 警告 · 耗时 ${c.elapsedSec}s`
        : `修改已写入，但 Overleaf 编译返回状态：${c.status}（${c.errorCount} 报错）。请展开下方日志核查。`;

      const errHtml = (c.errors || []).length
        ? `<div class="evidence-box" style="color:var(--prs-red)"><b>编译报错：</b><br>${c.errors.map(escHtml).join('<br>')}</div>`
        : '';

      $('push-step-running').hidden = true;
      $('push-step-result').hidden = false;
      $('push-step-result').innerHTML = `
        <div class="result-banner ${bannerCls}">
          <strong>${ok ? '✓ 已推送至 Overleaf 并编译通过' : '编译存在异常'}</strong><br>
          ${escHtml(summaryLine)}
          ${data.snapshotOk ? `<br><small>Overleaf 快照接口已返回确认：${escHtml(data.snapshotMessage || versionComment)}</small>` : (data.appliedCount > 0 ? `<br><small style="color:var(--prs-amber)">注意：${escHtml(data.snapshotMessage || '未确认历史快照')}</small>` : '')}
        </div>
        ${errHtml}
        <div class="result-actions">
          ${c.hasCachedPdf ? '<button class="btn btn-primary" id="btn-result-pdf">在线预览最新 PDF</button>' : ''}
          <a class="btn btn-subtle" href="${escHtml(data.overleafUrl || app.overleaf.projectUrl)}" target="_blank" rel="noopener">前往 Overleaf 打开项目 ↗</a>
          <button class="btn btn-subtle" data-close="push-dialog">完成</button>
        </div>
        <details class="log-details">
          <summary>查看 Overleaf 编译日志末尾（warnings: ${c.warningCount ?? 0}）</summary>
          <pre class="log-pre">${escHtml(c.logTail || '(无日志)')}</pre>
        </details>
      `;
      const pdfBtn = $('btn-result-pdf');
      if (pdfBtn) {
        pdfBtn.addEventListener('click', () => {
          $('push-dialog').close();
          openPdfModal();
        });
      }
    } catch (err) {
      $('push-step-running').hidden = true;
      $('push-step-result').hidden = false;
      $('push-step-result').innerHTML = `
        <div class="result-banner err"><strong>推送中止</strong><br>${escHtml(err.message)}</div>
        <div class="result-actions">
          <button class="btn btn-subtle" id="btn-retry-config">返回修改配置</button>
          <button class="btn btn-primary" data-close="push-dialog">关闭</button>
        </div>
      `;
      $('btn-retry-config')?.addEventListener('click', openPushDialog);
    }
  }

  async function compileOnlyAndPreview(openAfter = false) {
    if (!app.overleaf?.configured) {
      showToast('当前为本地离线模式：配置 .overleaf.env 后即可触发 Overleaf 在线编译与 PDF 预览。', 4000);
      return;
    }
    setSaveStatus('busy', 'Overleaf 编译中…');
    showToast('已向 Overleaf 发起在线编译，请稍候…', 4000);
    try {
      const res = await fetch('/api/overleaf/compile', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' });
      const c = await res.json();
      if (!res.ok || !c.ok) throw new Error(c.error || `编译状态：${c.status}`);
      app.overleaf.hasCachedPdf = Boolean(c.hasCachedPdf);
      app.state.lastCompile = c;
      setSaveStatus('ok', '编译通过');
      showToast(`编译成功 · ${c.pages ?? '?'} 页 · ${c.errorCount} 报错（${c.elapsedSec}s）`, 3500);
      if (openAfter && c.hasCachedPdf) openPdfModal();
    } catch (err) {
      setSaveStatus('error', '编译失败');
      showToast(`编译失败：${err.message}`, 4500);
    }
  }

  function openPdfModal() {
    if (!app.overleaf.hasCachedPdf) {
      if (!app.overleaf?.configured) {
        showToast('当前为本地离线模式且尚无缓存 PDF：配置 .overleaf.env 后即可在线编译预览。', 4000);
        return;
      }
      compileOnlyAndPreview(true);
      return;
    }
    const c = app.state.lastCompile;
    $('pdf-dialog-title').textContent = c?.pages
      ? `Overleaf 最新编译结果预览（${c.pages} 页 · ${c.errorCount || 0} 报错）`
      : 'Overleaf 最新编译结果预览';
    $('pdf-frame').src = `/api/overleaf/pdf?t=${Date.now()}`;
    $('pdf-dialog').showModal();
  }

  function openHistoryModal() {
    const body = $('history-body');
    if (!app.pushHistory.length) {
      body.innerHTML = `<div class="unchanged-banner">尚未执行过推送。确认修改后点击右上角「推送至 Overleaf」，每次推送与编译记录都会自动归档在这里。</div>`;
    } else {
      body.innerHTML = app.pushHistory.map((h) => `
        <div class="history-item">
          <div class="history-top">
            <span>${escHtml(h.localTime || h.pushedAt)}</span>
            <span class="status-pill ${h.compileStatus === 'success' ? 'status-approved' : 'status-needs_work'}">
              ${h.compileStatus === 'success' ? `编译通过 · ${h.pages ?? '?'} 页` : escHtml(h.compileStatus || '未知')}
            </span>
          </div>
          <div class="history-sub">
            推送章节：<b>${escHtml((h.appliedCodes || []).join('、') || '无新增改动')}</b>
            ${h.trackChanges ? ' · Track Changes 模式' : ' · 直接写入正文'}<br>
            历史快照：${escHtml(h.versionComment || '-')}（${h.errorCount || 0} 报错 / ${h.warningCount || 0} 警告）
          </div>
        </div>
      `).join('');
    }
    $('history-dialog').showModal();
  }

  function exportMarkdownReport() {
    const lines = [`# ${app.manuscript.projectTitle} — 三栏定稿审定报告`, ''];
    for (const it of app.manuscript.items) {
      const st = getItemState(it.id);
      const m = STATUS_META[st.status] || STATUS_META.unchanged;
      lines.push(`## ${it.code} · ${it.title} [${m.label}] (${it.lineRange})`);
      lines.push('', '### ① 原稿（中文）', getEffectiveOrigZh(it));
      lines.push('', '### ② AI 拟改（中文）', it.rev_zh);
      lines.push('', '### ③ 最终定稿（中文）', st.rev_zh);
      lines.push('', '### ③ 最终推送（English LaTeX）', '```latex', st.rev_en, '```');
      if (st.ownerNote.trim()) lines.push('', `> **审阅批注**：${st.ownerNote.trim()}`);
      lines.push('');
    }
    const blob = new Blob([lines.join('\n')], { type: 'text/markdown;charset=utf-8' });
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    const slug = String(app.manuscript?.brandName || 'PaperRevision').replace(/[^A-Za-z0-9_-]+/g, '_').replace(/^_+|_+$/g, '') || 'PaperRevision';
    a.download = `${slug}_Revision_Report_${new Date().toISOString().slice(0, 10)}.md`;
    a.click();
    URL.revokeObjectURL(a.href);
    showToast('已导出三栏审定报告 Markdown');
  }

  async function copyText(text, label) {
    try {
      await navigator.clipboard.writeText(text);
      showToast(`已复制${label}`);
    } catch {
      showToast('浏览器限制自动复制，请手动选中复制');
    }
  }

  function updateSegment(container, attr, value) {
    if (!container) return;
    for (const btn of container.querySelectorAll('button')) {
      btn.setAttribute('aria-pressed', String(btn.dataset[attr] === value));
    }
  }

  function setLangMode(lang) {
    app.lang = lang;
    savePref('prs_lang', lang);
    renderOutline();
    renderInspector();
  }

  function toggleSidebar() {
    app.sidebarCollapsed = !app.sidebarCollapsed;
    savePref('prs_sidebar_collapsed', app.sidebarCollapsed ? '1' : '0');
    applyLayoutState();
  }

  // ---- Event Wiring ----
  function bindEvents() {
    $('section-nav').addEventListener('click', (e) => {
      const btn = e.target.closest('.sec-tab');
      if (!btn) return;
      app.activeSection = btn.dataset.sec;
      renderAll();
    });

    $('outline-list').addEventListener('click', (e) => {
      const btn = e.target.closest('.outline-item');
      if (!btn) return;
      app.activeId = btn.dataset.id;
      app.origZhOpen = false;
      $('app-shell').dataset.mobile = 'detail';
      $('mob-list').setAttribute('aria-pressed', 'false');
      $('mob-detail').setAttribute('aria-pressed', 'true');
      renderOutline();
      renderInspector();
      $('inspector-scroll').scrollTop = 0;
    });

    $('btn-toggle-sidebar').addEventListener('click', toggleSidebar);

    const searchInput = $('search-input');
    searchInput.addEventListener('input', () => {
      app.search = searchInput.value;
      $('search-clear').hidden = !app.search;
      renderOutline();
      renderInspector();
    });
    $('search-clear').addEventListener('click', () => {
      searchInput.value = '';
      app.search = '';
      $('search-clear').hidden = true;
      renderOutline();
      renderInspector();
    });

    $('filter-segment').addEventListener('click', (e) => {
      const btn = e.target.closest('button[data-filter]');
      if (!btn) return;
      app.filter = btn.dataset.filter;
      updateSegment($('filter-segment'), 'filter', app.filter);
      renderOutline();
      renderInspector();
    });

    $('ins-lang-segment').addEventListener('click', (e) => {
      const btn = e.target.closest('button[data-lang]');
      if (!btn) return;
      setLangMode(btn.dataset.lang);
    });

    $('view-segment').addEventListener('click', (e) => {
      const btn = e.target.closest('button[data-view]');
      if (!btn) return;
      app.view = btn.dataset.view;
      savePref('prs_view', app.view);
      renderInspector();
    });

    $('tog-sync-scroll').addEventListener('click', () => {
      app.syncScroll = !app.syncScroll;
      savePref('prs_sync_scroll', app.syncScroll ? '1' : '0');
      $('tog-sync-scroll').setAttribute('aria-pressed', String(app.syncScroll));
      showToast(app.syncScroll ? '已开启三栏同步滚动' : '已关闭同步滚动，各栏独立滑动');
    });

    $('tog-strike').addEventListener('click', () => {
      app.showStrike = !app.showStrike;
      $('tog-strike').setAttribute('aria-pressed', String(app.showStrike));
      $('diff-canvas').classList.toggle('show-strike', app.showStrike);
    });
    $('tog-tint').addEventListener('click', () => {
      app.showTint = !app.showTint;
      $('tog-tint').setAttribute('aria-pressed', String(app.showTint));
      $('diff-canvas').classList.toggle('no-tint', !app.showTint);
    });
    $('tog-clean-tex').addEventListener('click', () => {
      app.cleanTex = !app.cleanTex;
      $('tog-clean-tex').setAttribute('aria-pressed', String(app.cleanTex));
      renderInspector();
    });

    // Smooth jump between ZH and EN three-pane studios
    $('btn-jump-en').addEventListener('click', () => {
      $('en-studio').scrollIntoView({ behavior: 'smooth', block: 'start' });
    });
    $('btn-jump-zh').addEventListener('click', () => {
      $('zh-studio').scrollIntoView({ behavior: 'smooth', block: 'start' });
    });

    // Decision buttons
    $('btn-mark-approved').addEventListener('click', () => setItemStatus(app.activeId, 'approved'));
    $('btn-mark-rework').addEventListener('click', () => {
      setItemStatus(app.activeId, 'needs_work');
      $('owner-note').focus();
    });
    $('btn-mark-keep').addEventListener('click', () => setItemStatus(app.activeId, 'unchanged'));

    // Approve all visible proposed items
    $('btn-approve-section').addEventListener('click', () => {
      const targets = getVisibleItems().filter((it) => {
        const s = getItemState(it.id).status;
        return (it.hasProposal || hasEffectiveChange(it)) && s !== 'approved' && s !== 'pushed';
      });
      if (!targets.length) {
        showToast('当前视图中没有待确认的修改章节');
        return;
      }
      for (const it of targets) queueSave(it.id, { status: 'approved' });
      renderAll();
      showToast(`已一键确认 ${targets.length} 节最终定稿，可随时推送至 Overleaf`);
    });

    // Pane 3 final-mode toggles (编辑 / 比原稿 / 比 AI)
    ['zh', 'en'].forEach((langKey) => {
      $(`${langKey}-final-mode`).addEventListener('click', (e) => {
        const btn = e.target.closest('button[data-fmode]');
        if (!btn) return;
        app.finalMode[langKey] = btn.dataset.fmode;
        const it = getItem(app.activeId);
        if (it) renderFinalPaneState(it, langKey);
        if (app.finalMode[langKey] === 'edit') $(`${langKey}-inline-editor`).focus();
      });

      $(`btn-${langKey}-undo`).addEventListener('click', () => {
        const it = getItem(app.activeId);
        if (!it) return;
        const prev = popUndo(langKey, it.id);
        if (prev === null) return;
        applyFinalDraft(langKey, prev, '已撤销上一步采用操作', false);
      });
    });

    // Full-column adopt buttons (① 原稿 全用 →, ② AI 拟改 全用 →)
    $('btn-zh-adopt-orig').addEventListener('click', () => {
      const it = getItem(app.activeId);
      if (!it) return;
      app.finalMode.zh = 'edit';
      applyFinalDraft('zh', getEffectiveOrigZh(it), '已将完整中文原稿载入「最终定稿」（可撤销）');
    });
    $('btn-zh-adopt-ai').addEventListener('click', () => {
      const it = getItem(app.activeId);
      if (!it) return;
      app.finalMode.zh = 'edit';
      applyFinalDraft('zh', it.rev_zh, '已将完整 AI 拟改中文载入「最终定稿」（可撤销）');
    });
    $('btn-en-adopt-orig').addEventListener('click', () => {
      const it = getItem(app.activeId);
      if (!it) return;
      app.finalMode.en = 'edit';
      applyFinalDraft('en', it.orig_en, '已将 Overleaf 英文原稿载入「最终推送 LaTeX」（可撤销）');
    });
    $('btn-en-adopt-ai').addEventListener('click', () => {
      const it = getItem(app.activeId);
      if (!it) return;
      app.finalMode.en = 'edit';
      applyFinalDraft('en', it.rev_en, '已将 AI 拟改英文载入「最终推送 LaTeX」（可撤销）');
    });

    // Copy buttons for all 6 panes
    $('btn-zh-copy-orig').addEventListener('click', () => { const it = getItem(app.activeId); if (it) copyText(getEffectiveOrigZh(it), '中文原稿'); });
    $('btn-zh-copy-ai').addEventListener('click', () => { const it = getItem(app.activeId); if (it) copyText(it.rev_zh, 'AI 拟改中文'); });
    $('btn-copy-zh').addEventListener('click', () => copyText($('zh-inline-editor').value, '中文最终定稿'));
    $('btn-en-copy-orig').addEventListener('click', () => { const it = getItem(app.activeId); if (it) copyText(it.orig_en, 'Overleaf 英文原稿'); });
    $('btn-en-copy-ai').addEventListener('click', () => { const it = getItem(app.activeId); if (it) copyText(it.rev_en, 'AI 拟改英文 LaTeX'); });
    $('btn-copy-en').addEventListener('click', () => copyText($('en-inline-editor').value, '最终推送英文 LaTeX'));

    // Delegated paragraph-level 1-click adoption ("采用此段 →")
    $('diff-canvas').addEventListener('click', (e) => {
      const btn = e.target.closest('.para-adopt-btn');
      if (!btn) return;
      e.stopPropagation();
      adoptParagraph(btn.dataset.adoptLang, btn.dataset.adoptSide, Number(btn.dataset.paraIdx));
    });

    // Direct Chinese Editor (IME-safe, zero reference-pane DOM thrash!)
    const commitZhEdit = () => {
      const it = getItem(app.activeId);
      if (!it) return;
      const val = $('zh-inline-editor').value;
      const origZh = getEffectiveOrigZh(it);
      const st = getItemState(it.id);
      const matchesAi = val.trim() === it.rev_zh.trim();
      const matchesOrig = val.trim() === origZh.trim();
      const needsSync = !matchesAi && !(matchesOrig && st.rev_en.trim() === it.orig_en.trim());
      const nextStatus = matchesOrig && st.rev_en.trim() === it.orig_en.trim()
        ? 'unchanged'
        : (st.status === 'unchanged' ? 'pending' : st.status);
      queueSave(it.id, {
        rev_zh: val,
        zhNeedsEnSync: needsSync,
        zhEditedAt: new Date().toISOString(),
        status: nextStatus,
      });
      renderFinalPaneState(it, 'zh');
      renderStats();
      renderOutline();
    };
    $('zh-inline-editor').addEventListener('compositionstart', () => { app.isComposingZh = true; });
    $('zh-inline-editor').addEventListener('compositionend', () => {
      app.isComposingZh = false;
      commitZhEdit();
    });
    $('zh-inline-editor').addEventListener('input', () => {
      autoResize($('zh-inline-editor'));
      if (app.isComposingZh) return;
      commitZhEdit();
    });

    // Direct English LaTeX Editor (Always Visible!)
    $('en-inline-editor').addEventListener('input', (e) => {
      const it = getItem(app.activeId);
      if (!it) return;
      const val = e.target.value;
      const st = getItemState(it.id);
      const nextStatus = st.status === 'unchanged' && val.trim() !== it.orig_en.trim() ? 'pending' : st.status;
      queueSave(it.id, {
        rev_en: val,
        zhNeedsEnSync: false,
        enSyncedAt: new Date().toISOString(),
        status: nextStatus,
      });
      autoResize(e.target);
      renderFinalPaneState(it, 'en');
      renderStats();
      renderOutline();
    });

    // Optional Chinese Original Translation Override
    $('btn-toggle-orig-zh').addEventListener('click', () => {
      app.origZhOpen = !app.origZhOpen;
      renderInspector();
      if (app.origZhOpen) $('orig-zh-editor').focus();
    });
    $('orig-zh-editor').addEventListener('input', (e) => {
      const it = getItem(app.activeId);
      if (!it) return;
      queueSave(it.id, { orig_zh: e.target.value });
      autoResize(e.target);
      renderReferencePanes(it, 'zh');
      renderFinalPaneState(it, 'zh');
    });
    $('btn-reset-orig-zh').addEventListener('click', () => {
      const it = getItem(app.activeId);
      if (!it) return;
      $('orig-zh-editor').value = it.orig_zh;
      queueSave(it.id, { orig_zh: '' });
      autoResize($('orig-zh-editor'));
      renderReferencePanes(it, 'zh');
      renderFinalPaneState(it, 'zh');
      showToast('已恢复默认中文原稿译文');
    });

    $('btn-mark-en-synced').addEventListener('click', () => {
      const it = getItem(app.activeId);
      if (!it) return;
      queueSave(it.id, { zhNeedsEnSync: false, enSyncedAt: new Date().toISOString() });
      renderAll();
      showToast('已清除待同步英文标记');
    });

    // Chinese-edits pending English sync modal
    $('btn-zh-sync-list').addEventListener('click', openZhSyncDialog);
    $('zh-sync-body').addEventListener('click', (e) => {
      const btn = e.target.closest('.btn-jump-item');
      if (!btn) return;
      app.activeId = btn.dataset.jumpId;
      $('zh-sync-dialog').close();
      renderOutline();
      renderInspector();
    });
    $('btn-copy-sync-prompt').addEventListener('click', () => {
      const list = (app.manuscript?.items || []).filter((it) => getItemState(it.id).zhNeedsEnSync);
      const codes = list.map((it) => `${it.code}(${it.id})`).join('、');
      const prompt = `请读取工作台 state.json 中我已微调的中文最终定稿（${codes}），将其精准译回学术英文 LaTeX 并更新回工作台英文栏，不要直接推送 Overleaf，等我复核确认后再推。`;
      copyText(prompt, '同步口令');
    });

    // Owner note
    $('owner-note').addEventListener('input', (e) => {
      const it = getItem(app.activeId);
      if (!it) return;
      queueSave(it.id, { ownerNote: e.target.value });
      $('note-saved').textContent = e.target.value.trim() ? '已记录' : '';
      renderOutline();
    });

    // Wire synchronized scrolling & peer paragraph hover on both ZH and EN studios
    wireSyncScroll('zh');
    wireSyncScroll('en');
    wirePeerHover('zh-tri-stage');
    wirePeerHover('en-tri-stage');

    // Prev / Next
    $('btn-prev').addEventListener('click', () => stepItem(-1));
    $('btn-next').addEventListener('click', () => stepItem(1));

    // Topbar actions
    $('btn-sync').addEventListener('click', syncOverleaf);
    $('btn-pdf').addEventListener('click', openPdfModal);
    $('btn-push').addEventListener('click', openPushDialog);
    $('btn-confirm-push').addEventListener('click', executePush);
    $('push-checklist').addEventListener('change', updatePushSummary);
    $('btn-pdf-recompile').addEventListener('click', () => compileOnlyAndPreview(true));

    // More popover menu
    $('btn-more').addEventListener('click', (e) => {
      e.stopPropagation();
      const menu = $('more-menu');
      const open = menu.hidden;
      menu.hidden = !open;
      $('btn-more').setAttribute('aria-expanded', String(open));
    });
    document.addEventListener('click', () => {
      $('more-menu').hidden = true;
      $('btn-more').setAttribute('aria-expanded', 'false');
    });

    $('act-history').addEventListener('click', openHistoryModal);
    $('act-compile-only').addEventListener('click', () => compileOnlyAndPreview(false));
    $('act-export-md').addEventListener('click', exportMarkdownReport);
    $('act-export-json').addEventListener('click', () => { window.location.href = '/api/export/backup'; });
    $('act-import-json').addEventListener('click', () => $('import-file').click());
    $('import-file').addEventListener('change', async (e) => {
      const f = e.target.files?.[0];
      if (!f) return;
      try {
        const obj = JSON.parse(await f.text());
        const res = await fetch('/api/import/backup', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(obj),
        });
        const data = await res.json();
        if (!res.ok || !data.ok) throw new Error(data.error || '导入失败');
        await loadBootstrap();
        showToast('备份已恢复 ✓');
      } catch (err) {
        showToast(`恢复失败：${err.message}`, 3600);
      } finally {
        e.target.value = '';
      }
    });
    $('act-reload-ms').addEventListener('click', async () => {
      const res = await fetch('/api/manuscript/reload', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' });
      if (res.ok) {
        await loadBootstrap();
        showToast('已重载最新章节目录 ✓');
      }
    });

    document.addEventListener('click', (e) => {
      const btn = e.target.closest('[data-close]');
      if (!btn) return;
      $(btn.dataset.close)?.close();
    });

    // Mobile switcher
    $('mob-list').addEventListener('click', () => {
      $('app-shell').dataset.mobile = 'list';
      $('mob-list').setAttribute('aria-pressed', 'true');
      $('mob-detail').setAttribute('aria-pressed', 'false');
    });
    $('mob-detail').addEventListener('click', () => {
      $('app-shell').dataset.mobile = 'detail';
      $('mob-list').setAttribute('aria-pressed', 'false');
      $('mob-detail').setAttribute('aria-pressed', 'true');
    });

    // Keyboard shortcuts
    document.addEventListener('keydown', (e) => {
      if (e.target && ['INPUT', 'TEXTAREA', 'SELECT'].includes(e.target.tagName)) return;
      if (e.metaKey || e.ctrlKey || e.altKey) return;
      if (e.key === '[') { e.preventDefault(); toggleSidebar(); }
      else if (e.key === 'ArrowDown' || e.key === 'j') { e.preventDefault(); stepItem(1); }
      else if (e.key === 'ArrowUp' || e.key === 'k') { e.preventDefault(); stepItem(-1); }
      else if (e.key === 'a' || e.key === 'A') { e.preventDefault(); setItemStatus(app.activeId, 'approved'); }
      else if (e.key === 'n' || e.key === 'N') { e.preventDefault(); setItemStatus(app.activeId, 'needs_work'); $('owner-note').focus(); }
    });
  }

  async function loadBootstrap() {
    setSaveStatus('busy', '正在读取稿件…');
    try {
      const res = await fetch('/api/bootstrap');
      const data = await res.json();
      app.manuscript = data.manuscript;
      app.state = data.state;
      app.pushHistory = data.pushHistory || [];
      app.overleaf = data.overleaf || {};
      const brand = app.manuscript.brandName || 'Paper Revision';
      const venue = app.manuscript.targetVenue || 'LaTeX Manuscript';
      const mark = app.manuscript.brandMark || brand.replace(/[^A-Za-z0-9]/g, '').slice(0, 2).toUpperCase() || 'PR';
      const texFile = app.manuscript.texFile || 'main.tex';
      document.title = `${brand} · 论文修改工作台`;
      if ($('brand-mark')) $('brand-mark').textContent = mark;
      if ($('brand-name')) $('brand-name').textContent = brand;
      if ($('brand-venue')) $('brand-venue').textContent = venue;
      if ($('push-tex-file')) $('push-tex-file').textContent = texFile;

      const olUrl = app.overleaf.projectUrl || app.manuscript.overleafUrl || '';
      const olId = app.overleaf.projectId || app.manuscript.overleafProjectId || '';
      const olLink = $('overleaf-link');
      if (olLink) {
        if (app.overleaf.configured && olUrl) {
          olLink.href = olUrl;
          olLink.textContent = olId ? `Overleaf ${olId.slice(0, 8)} ↗` : 'Overleaf 项目 ↗';
          olLink.style.pointerEvents = '';
          olLink.removeAttribute('aria-disabled');
        } else {
          olLink.removeAttribute('href');
          olLink.textContent = '本地离线模式（未连接 Overleaf）';
          olLink.style.pointerEvents = 'none';
          olLink.setAttribute('aria-disabled', 'true');
        }
      }
      const pushLink = $('push-target-link');
      if (pushLink) {
        if (app.overleaf.configured && olUrl) {
          pushLink.href = olUrl;
          pushLink.textContent = olUrl.replace(/^https?:\/\//, '');
        } else {
          pushLink.removeAttribute('href');
          pushLink.textContent = '本地离线模式（未配置 .overleaf.env）';
        }
      }
      const pdfOl = $('pdf-overleaf-link');
      if (pdfOl) {
        if (app.overleaf.configured && olUrl) {
          pdfOl.href = olUrl;
          pdfOl.hidden = false;
        } else {
          pdfOl.hidden = true;
        }
      }
      if (!app.activeId || !(app.manuscript.items || []).some((x) => x.id === app.activeId)) {
        app.activeId = app.manuscript.items?.[0]?.id || null;
      }
      setSaveStatus('ok', '已自动保存');
      renderAll();
    } catch (err) {
      setSaveStatus('error', '连接失败');
      showToast(`无法加载工作台数据：${err.message}`, 5000);
    }
  }

  window.addEventListener('beforeunload', () => {
    if (Object.keys(app.pendingPatch).length) {
      const items = app.pendingPatch;
      app.pendingPatch = {};
      try {
        fetch('/api/state', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ items }),
          keepalive: true,
        });
      } catch {}
    }
  });

  bindEvents();
  loadBootstrap();
})();
