/* Account chooser, sidebar switcher and the archive recycle bin. */
(() => {
  const $ = id => document.getElementById(id);
  const escape = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const body = document.body;
  const accountName = body.dataset.accountName || 'this account';
  const gate = $('profileGate');
  const switcher = $('accountSwitch');
  const menu = $('accountMenu');
  let choosing = false;

  const wait = ms => new Promise(resolve => setTimeout(resolve, ms));

  function profileMeta(profileId) {
    const nodes = Array.from(document.querySelectorAll(`[data-pick="${CSS.escape(profileId)}"]`));
    const el = nodes.find(node => node.closest('.account-menu')) || nodes[0];
    if (!el) return {name: profileId, initials: (profileId || '?').slice(0, 1).toUpperCase(), color: '#237456'};
    return {
      name: el.querySelector('.pg-name, .acct-item-copy strong')?.textContent.trim() || profileId,
      initials: el.querySelector('.pg-avatar, .acct-avatar')?.textContent.trim() || profileId.slice(0, 1).toUpperCase(),
      color: el.style.getPropertyValue('--accent') || '#237456',
    };
  }

  function toggleMenu(open) {
    if (!menu || !switcher) return;
    menu.hidden = !open;
    switcher.setAttribute('aria-expanded', String(open));
    switcher.classList.toggle('open', open);
  }

  function toast(message) {
    let el = document.querySelector('.profile-toast');
    if (!el) {
      el = document.createElement('div');
      el.className = 'profile-toast';
      document.body.append(el);
    }
    el.textContent = message;
    el.classList.add('on');
    clearTimeout(el._timer);
    el._timer = setTimeout(() => el.classList.remove('on'), 4200);
  }

  function showVeil(meta, title) {
    const veil = document.createElement('div');
    veil.className = 'switch-veil';
    veil.style.setProperty('--accent', meta.color);
    veil.innerHTML = `<div class="switch-orb">${escape(meta.initials)}</div><strong>${escape(title)}</strong><small>Loading your workspace…</small><div class="switch-track"><i></i></div>`;
    document.body.append(veil);
    requestAnimationFrame(() => veil.classList.add('on'));
    return veil;
  }

  async function choose(profileId, source) {
    if (choosing) return;
    choosing = true;
    const meta = profileMeta(profileId);
    const card = source === 'gate' ? document.querySelector(`.pg-card[data-pick="${CSS.escape(profileId)}"]`) : null;
    try {
      const response = await fetch('/api/profiles/select', {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({profile: profileId}),
      });
      const result = await response.json();
      if (!response.ok) throw Error(result.error || 'Could not switch accounts.');
      if (gate) {
        card?.classList.add('picked');
        gate.classList.add('out');
        await wait(430);
      } else {
        showVeil(meta, `Opening ${meta.name}'s workspace`);
        await wait(540);
      }
      location.reload();
    } catch (error) {
      choosing = false;
      toast(error.message);
    }
  }

  async function openArchives() {
    toggleMenu(false);
    if (document.querySelector('.archive-dialog')) return;
    const dialog = document.createElement('dialog');
    dialog.className = 'archive-dialog';
    dialog.innerHTML = `<div class="ad-head"><div><span class="eyebrow">RECYCLE BIN</span><h2>Archived workspaces</h2><p>Archived data is invisible to outreach. Restoring copies a workspace into <b>${escape(accountName)}</b>; the current one is archived first.</p></div><button type="button" class="sk-button" data-close>Close</button></div><div class="ad-list"><div class="ad-empty"><strong>Loading archives…</strong></div></div>`;
    document.body.append(dialog);
    dialog.showModal();
    dialog.querySelector('[data-close]').onclick = () => dialog.close();
    dialog.addEventListener('close', () => dialog.remove());
    const list = dialog.querySelector('.ad-list');
    try {
      const response = await fetch('/api/profiles/archives');
      const result = await response.json();
      if (!response.ok) throw Error(result.error || 'Could not load archives.');
      list.innerHTML = result.archives.length ? result.archives.map(item => `<div class="ad-row"><span class="ad-icon">${window.ico ? window.ico('trash') : ''}</span><div class="ad-copy"><strong>${escape(item.label)}</strong><small>${escape(item.created_label)} · ${formatBytes(item.bytes)} · ${item.contacts.toLocaleString()} conversation${item.contacts === 1 ? '' : 's'}</small><span class="ad-file">${escape(item.name)}</span></div><button type="button" class="sk-button primary" data-restore="${escape(item.name)}" data-label="${escape(item.label)}">Restore</button></div>`).join('') : '<div class="ad-empty"><strong>Nothing archived yet.</strong><p>Archive a workspace or use “Reset workspace”, and it will wait here — safely out of outreach’s reach.</p></div>';
      list.querySelectorAll('[data-restore]').forEach(button => button.onclick = () => restore(dialog, button));
    } catch (error) {
      list.innerHTML = `<div class="ad-empty"><strong>Archives unavailable</strong><p>${escape(error.message)}</p></div>`;
    }
  }

  async function restore(dialog, button) {
    const name = button.dataset.restore;
    const label = button.dataset.label || name;
    if (!confirm(`Restore “${label}” into ${accountName}? The current workspace is copied to the bin first, and outreach will see the restored conversations.`)) return;
    button.disabled = true;
    button.textContent = 'Restoring…';
    dialog.querySelectorAll('.ad-error').forEach(el => el.remove());
    try {
      const response = await fetch('/api/profiles/restore', {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({name}),
      });
      const result = await response.json();
      if (!response.ok) throw Error(result.error || 'Could not restore this archive.');
      dialog.querySelector('.ad-head').insertAdjacentHTML('afterend', '<p class="ad-error ok">Restored. Reloading your workspace…</p>');
      showVeil({name: accountName, initials: accountName.slice(0, 1).toUpperCase(), color: '#237456'}, 'Restoring your workspace');
      await wait(720);
      location.reload();
    } catch (error) {
      dialog.querySelector('.ad-head').insertAdjacentHTML('afterend', `<p class="ad-error">${escape(error.message)}</p>`);
      button.disabled = false;
      button.textContent = 'Restore';
    }
  }

  function formatBytes(bytes) {
    if (bytes > 1024 * 1024) return (bytes / 1024 / 1024).toFixed(1) + ' MB';
    if (bytes > 1024) return Math.round(bytes / 1024) + ' KB';
    return bytes + ' B';
  }

  document.addEventListener('click', event => {
    const pick = event.target.closest('[data-pick]');
    if (pick) {
      event.preventDefault();
      if (pick.closest('.account-menu') && pick.dataset.pick === body.dataset.account) {
        toggleMenu(false);
        return;
      }
      choose(pick.dataset.pick, pick.closest('.profile-gate') ? 'gate' : 'menu');
      return;
    }
    if (event.target.closest('#openArchives') || event.target.closest('#gateArchives')) {
      event.preventDefault();
      openArchives();
    }
  });

  if (switcher) {
    switcher.addEventListener('click', event => {
      event.stopPropagation();
      toggleMenu(menu.hidden);
    });
    document.addEventListener('click', event => {
      if (!menu || menu.hidden) return;
      if (event.target.closest('#accountMenu') || event.target.closest('#accountSwitch')) return;
      toggleMenu(false);
    });
    document.addEventListener('keydown', event => {
      if (event.key === 'Escape' && menu && !menu.hidden) toggleMenu(false);
    });
  }
})();
