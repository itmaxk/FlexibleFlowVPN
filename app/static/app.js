function app() {
  return {
    // State
    tab: 'servers',
    profiles: [],
    activeProfileId: '',
    servers: [],
    rules: [],
    presets: [],
    clients: [],
    clientConfigs: [],
    stealth: {},
    deployStatus: {},
    monitorStats: {},
    alertMsg: '',

    // Modals
    showNewProfile: false,
    showServerForm: false,
    showRuleForm: false,
    showClientForm: false,

    // Forms
    newProfile: { name: '', description: '' },
    serverForm: _emptyServer(),
    editingServer: null,
    ruleForm: { name: '', rule_type: 'domain', value: '', target: 'eu', priority: 100 },
    newClientName: '',

    // ── Init ──
    async init() {
      await this.loadProfiles();
    },

    // ── API helpers ──
    async api(url, opts = {}) {
      try {
        const res = await fetch(url, {
          headers: { 'Content-Type': 'application/json', ...opts.headers },
          ...opts,
        });
        if (!res.ok) {
          const err = await res.json().catch(() => ({ detail: res.statusText }));
          throw new Error(err.detail || JSON.stringify(err));
        }
        return await res.json();
      } catch (e) {
        this.alertMsg = e.message;
        throw e;
      }
    },

    showAlert(message, timeout = 0) {
      this.alertMsg = message;
      if (timeout > 0) {
        setTimeout(() => {
          if (this.alertMsg === message) {
            this.alertMsg = '';
          }
        }, timeout);
      }
    },

    // ── Profiles ──
    async loadProfiles() {
      this.profiles = await this.api('/api/profiles');
      if (this.profiles.length && !this.activeProfileId) {
        const active = this.profiles.find(p => p.is_active) || this.profiles[0];
        this.activeProfileId = active.id;
        await this.loadProfile();
      }
    },

    async loadProfile() {
      if (!this.activeProfileId) return;
      const pid = this.activeProfileId;
      this.servers = await this.api(`/api/servers?profile_id=${pid}`);
      this.rules = await this.api(`/api/routing/rules?profile_id=${pid}`);
      this.presets = await this.api(`/api/routing/presets?profile_id=${pid}`);
      this.clients = await this.api(`/api/clients?profile_id=${pid}`);
      this.stealth = await this.api(`/api/clients/stealth?profile_id=${pid}`);
      this.clientConfigs = [];
    },

    openNewProfile() {
      this.newProfile = { name: '', description: '' };
      this.showNewProfile = true;
    },

    async createProfile() {
      const profile = {
        name: this.newProfile.name.trim(),
        description: this.newProfile.description.trim(),
      };
      if (!profile.name) {
        this.showAlert('Введите название профиля.', 2000);
        return;
      }

      const created = await this.api('/api/profiles', {
        method: 'POST',
        body: JSON.stringify(profile),
      });
      await this.api(`/api/profiles/${created.id}`, {
        method: 'PUT',
        body: JSON.stringify({ is_active: true }),
      });
      this.newProfile = { name: '', description: '' };
      this.showNewProfile = false;
      await this.loadProfiles();
      this.activeProfileId = created.id;
      await this.loadProfile();
      this.showAlert(`Профиль "${created.name}" создан.`, 2500);
    },

    async deleteCurrentProfile() {
      if (!confirm('Удалить профиль и все данные?')) return;
      await this.api(`/api/profiles/${this.activeProfileId}`, { method: 'DELETE' });
      this.activeProfileId = '';
      this.servers = [];
      this.rules = [];
      this.clients = [];
      await this.loadProfiles();
    },

    // ── Servers ──
    serversByTier(tier) {
      return this.servers.filter(s => s.tier === tier);
    },

    tierLabel(t) {
      return { ru: 'RU (Россия)', eu: 'EU (Европа)', us: 'US (США)' }[t] || t;
    },

    editServer(s) {
      this.editingServer = s;
      this.serverForm = { ...s, ssh_password: '' };
      this.showServerForm = true;
    },

    async saveServer() {
      const pid = this.activeProfileId;
      if (this.editingServer) {
        await this.api(`/api/servers/${this.editingServer.id}`, {
          method: 'PUT',
          body: JSON.stringify(this.serverForm),
        });
      } else {
        await this.api('/api/servers', {
          method: 'POST',
          body: JSON.stringify({ ...this.serverForm, profile_id: pid }),
        });
      }
      this.showServerForm = false;
      this.editingServer = null;
      this.serverForm = _emptyServer();
      this.servers = await this.api(`/api/servers?profile_id=${pid}`);
    },

    async deleteServer(id) {
      if (!confirm('Удалить сервер?')) return;
      await this.api(`/api/servers/${id}`, { method: 'DELETE' });
      this.servers = await this.api(`/api/servers?profile_id=${this.activeProfileId}`);
    },

    async testSSH(id) {
      const res = await this.api(`/api/servers/${id}/test-ssh`, { method: 'POST' });
      this.showAlert(res.ok ? `SSH OK: ${res.output}` : `SSH Error: ${res.error}`);
    },

    // ── Routing ──
    targetBadge(t) {
      return { direct: 'badge-green', eu: 'badge-blue', us: 'badge-yellow', block: 'badge-red' }[t] || '';
    },

    isPresetActive(name) {
      return this.presets.some(p => p.name === name && p.is_active);
    },

    async toggleRule(r) {
      await this.api(`/api/routing/rules/${r.id}`, {
        method: 'PUT',
        body: JSON.stringify({ enabled: !r.enabled }),
      });
      this.rules = await this.api(`/api/routing/rules?profile_id=${this.activeProfileId}`);
    },

    async createRule() {
      await this.api('/api/routing/rules', {
        method: 'POST',
        body: JSON.stringify({ ...this.ruleForm, profile_id: this.activeProfileId }),
      });
      this.showRuleForm = false;
      this.ruleForm = { name: '', rule_type: 'domain', value: '', target: 'eu', priority: 100 };
      this.rules = await this.api(`/api/routing/rules?profile_id=${this.activeProfileId}`);
    },

    async deleteRule(id) {
      await this.api(`/api/routing/rules/${id}`, { method: 'DELETE' });
      this.rules = await this.api(`/api/routing/rules?profile_id=${this.activeProfileId}`);
    },

    async activatePreset(name) {
      const res = await this.api(`/api/routing/presets/${name}/activate?profile_id=${this.activeProfileId}`, { method: 'POST' });
      this.rules = await this.api(`/api/routing/rules?profile_id=${this.activeProfileId}`);
      this.presets = await this.api(`/api/routing/presets?profile_id=${this.activeProfileId}`);
      if (res.rules_created === 0) {
        this.showAlert('Этот пресет уже применён.', 2000);
      }
    },

    async clearAllRules() {
      if (!confirm('Удалить все правила маршрутизации для текущего профиля?')) return;
      const res = await this.api(`/api/routing/rules?profile_id=${this.activeProfileId}`, { method: 'DELETE' });
      this.rules = [];
      this.presets = await this.api(`/api/routing/presets?profile_id=${this.activeProfileId}`);
      this.showAlert(`Удалено правил: ${res.rules_removed}`, 2500);
    },

    // ── Stealth ──
    async saveStealth() {
      this.stealth = await this.api(`/api/clients/stealth?profile_id=${this.activeProfileId}`, {
        method: 'PUT',
        body: JSON.stringify(this.stealth),
      });
    },

    // ── Clients ──
    async createClient() {
      await this.api('/api/clients', {
        method: 'POST',
        body: JSON.stringify({ profile_id: this.activeProfileId, name: this.newClientName }),
      });
      this.showClientForm = false;
      this.newClientName = '';
      this.clients = await this.api(`/api/clients?profile_id=${this.activeProfileId}`);
    },

    async loadClientConfigs() {
      this.clientConfigs = await this.api(`/api/clients/configs?profile_id=${this.activeProfileId}`);
    },

    downloadConfig(cc) {
      const blob = new Blob([JSON.stringify(cc.xray_client_json, null, 2)], { type: 'application/json' });
      const a = document.createElement('a');
      a.href = URL.createObjectURL(blob);
      a.download = `${cc.client_name}_xray.json`;
      a.click();
    },

    copyText(text) {
      navigator.clipboard.writeText(text).then(() => {
        this.showAlert('Скопировано!', 1500);
      });
    },

    // ── Deploy ──
    async deployAll() {
      if (!confirm('Запустить полный деплой каскада?')) return;
      await this.api(`/api/deploy?profile_id=${this.activeProfileId}`, { method: 'POST' });
      this.showAlert('Деплой запущен. Перейдите во вкладку Деплой для отслеживания.');
      this.tab = 'deploy';
      setTimeout(() => this.loadDeployStatus(), 3000);
    },

    async loadDeployStatus() {
      this.deployStatus = await this.api(`/api/deploy/status?profile_id=${this.activeProfileId}`);
      // Auto-refresh if running
      if (this.deployStatus.deploy?.status === 'running') {
        setTimeout(() => this.loadDeployStatus(), 5000);
      }
    },

    // ── Monitor ──
    async loadMonitorStats() {
      this.monitorStats = await this.api(`/api/monitor/stats?profile_id=${this.activeProfileId}`);
    },

    // ── Backup ──
    async restoreBackup(event) {
      const file = event.target.files[0];
      if (!file) return;
      const formData = new FormData();
      formData.append('file', file);
      const res = await fetch('/api/backup/restore', { method: 'POST', body: formData });
      const data = await res.json();
      this.showAlert(data.ok ? 'Бэкап восстановлен!' : `Ошибка: ${data.detail}`);
      await this.loadProfiles();
    },
  };
}

window.app = app;

function registerAlpineApp() {
  if (window.Alpine) {
    window.Alpine.data('app', app);
  }
}

registerAlpineApp();
document.addEventListener('alpine:init', registerAlpineApp);

function _emptyServer() {
  return {
    name: '', tier: 'eu', host: '', domain: '',
    ssh_port: 22, ssh_user: 'root', ssh_key_path: '', ssh_password: '',
    xray_port: 443, xray_chain_port: 8443,
    reality_sni: 'google.com', reality_fp: 'chrome',
    is_primary: true, fallback_order: 0, warp_enabled: false,
  };
}

document.addEventListener('DOMContentLoaded', () => {
  // Fallback for environments where Alpine CDN is unavailable.
  if (window.Alpine) {
    return;
  }
  initProfileFallback();
});

function initProfileFallback() {
  const button = document.getElementById('new-profile-btn');
  const modal = document.getElementById('new-profile-modal');
  const nameInput = document.getElementById('new-profile-name');
  const descriptionInput = document.getElementById('new-profile-description');
  const submitButton = document.getElementById('new-profile-submit');
  const cancelButton = document.getElementById('new-profile-cancel');
  const profileSelect = document.getElementById('profile-select');

  if (!button || !modal || !nameInput || !descriptionInput || !submitButton) {
    return;
  }

  for (const element of document.querySelectorAll('[x-cloak]')) {
    element.removeAttribute('x-cloak');
  }

  modal.style.display = 'none';

  const api = async (url, opts = {}) => {
    const res = await fetch(url, {
      headers: { 'Content-Type': 'application/json', ...opts.headers },
      ...opts,
    });
    if (!res.ok) {
      const err = await res.json().catch(() => ({ detail: res.statusText }));
      throw new Error(err.detail || JSON.stringify(err));
    }
    return await res.json();
  };

  const openModal = () => {
    modal.style.display = 'flex';
    nameInput.focus();
  };

  const closeModal = () => {
    modal.style.display = 'none';
    nameInput.value = '';
    descriptionInput.value = '';
    submitButton.disabled = true;
  };

  const syncSubmitState = () => {
    submitButton.disabled = !nameInput.value.trim();
  };

  const refreshProfiles = async (activeId = '') => {
    if (!profileSelect) {
      return;
    }
    const profiles = await api('/api/profiles');
    profileSelect.innerHTML = '<option value="">-- Профиль --</option>';
    for (const profile of profiles) {
      const option = document.createElement('option');
      option.value = String(profile.id);
      option.textContent = profile.name;
      profileSelect.appendChild(option);
    }
    if (activeId) {
      profileSelect.value = String(activeId);
    }
  };

  const createProfile = async () => {
    const name = nameInput.value.trim();
    const description = descriptionInput.value.trim();
    if (!name) {
      window.alert('Введите название профиля.');
      syncSubmitState();
      return;
    }

    try {
      submitButton.disabled = true;
      const created = await api('/api/profiles', {
        method: 'POST',
        body: JSON.stringify({ name, description }),
      });
      await api(`/api/profiles/${created.id}`, {
        method: 'PUT',
        body: JSON.stringify({ is_active: true }),
      });
      await refreshProfiles(created.id);
      closeModal();
      window.alert(`Профиль "${created.name}" создан.`);
    } catch (error) {
      window.alert(error.message || 'Не удалось создать профиль.');
      syncSubmitState();
    }
  };

  button.addEventListener('click', openModal);
  cancelButton?.addEventListener('click', closeModal);
  modal.addEventListener('click', (event) => {
    if (event.target === modal) {
      closeModal();
    }
  });
  nameInput.addEventListener('input', syncSubmitState);
  nameInput.addEventListener('keydown', (event) => {
    if (event.key === 'Enter') {
      event.preventDefault();
      createProfile();
    }
  });
  descriptionInput.addEventListener('keydown', (event) => {
    if (event.key === 'Enter') {
      event.preventDefault();
      createProfile();
    }
  });
  submitButton.addEventListener('click', createProfile);

  syncSubmitState();
  refreshProfiles().catch(() => {});
}
