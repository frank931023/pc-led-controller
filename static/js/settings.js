'use strict';

// Settings page: the PC ACQUA Automation runs on and the token both sides use
// (GET / PUT /api/settings/acqua). The token is never shown: an empty field keeps the saved one.
// Ask before running: a setup ACQUA sends waits for Run / Cancel in the job window (motion.js).

async function loadSettings() {
  const res = await api('GET', '/api/settings/acqua');
  if (!res.ok) { $('#acqua-err').textContent = res.error; return; }
  renderAcqua(res.data.acqua);
}

async function saveAcqua(e) {
  e.preventDefault();
  const body = { host: $('#acqua-host').value.trim(), ask: $('#acqua-ask').checked };
  if ($('#acqua-token').value) body.token = $('#acqua-token').value;
  const res = await api('PUT', '/api/settings/acqua', body);
  $('#acqua-err').textContent = res.ok ? '' : res.error;
  if (!res.ok) return;
  $('#acqua-token').value = '';
  renderAcqua(res.data.acqua);
  toast('Saved');
}

function renderAcqua(acqua) {
  $('#acqua-host').value = acqua.host;
  $('#acqua-ask').checked = acqua.ask;
  $('#acqua-token').placeholder = acqua.token_set ? 'Saved' : '';
  $('#acqua-state').textContent = acqua.ready ? 'Linked' : 'Not linked';
  $('#acqua-reports').innerHTML = acqua.reports.length
    ? `<table class="set-rep">${acqua.reports.map((r) => `<tr>
        <td>${esc(new Date(r.at * 1000).toLocaleTimeString())}</td><td>${esc(r.setup_id)}</td>
        <td>${esc(r.state)}</td><td>${esc(r.answer)}</td></tr>`).join('')}</table>`
    : '<div class="empty">None yet</div>';
}
