function app() {
  return {
    // State
    tab: 'servers',
    profiles: [],
    activeProfileId: '',
    currentProfile: null,
    servers: [],
    rules: [],
    presets: [],
    clients: [],
    clientConfigs: [],
    stealth: {},
    deployStatus: {},
    monitorStats: {},
    trafficCheck: null,
    trafficCheckLoading: false,
    domainCheckInput: '',
    domainCheckResult: null,
    domainCheckLoading: false,
    applyRoutingLoading: false,
    routingPushState: {},
    showRoutingError: false,
    adblockForm: { value: '' },
    showAdblockForm: false,
    telegramSettings: { bot_token: '', chat_id: '' },
    telegramContacts: [],
    showContactForm: false,
    newContact: { name: '', chat_id: '' },
    alertMsg: '',

    // Modals
    showNewProfile: false,
    showServerForm: false,
    showRuleForm: false,
    showClientForm: false,

    // Forms
    newProfile: { name: '', description: '', install_mode: 'cascade' },
    serverForm: _emptyServer(),
    editingServer: null,
    ruleForm: { name: '', rule_type: 'domain', value: '', target: 'eu', priority: 100 },
    newClientName: '',

    // ── Init ──
    async init() {
      await this.loadProfiles();
      try {
        await this.loadTelegramSettings();
      } catch (_) {
        // Keep the main UI usable even if optional settings fail to load.
      }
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
        if (!opts.silent) this.alertMsg = e.message;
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
      if (this.activeProfileId) {
        this.currentProfile = this.profiles.find(p => String(p.id) === String(this.activeProfileId)) || null;
      }
      if (this.profiles.length && !this.activeProfileId) {
        const active = this.profiles.find(p => p.is_active) || this.profiles[0];
        this.activeProfileId = active.id;
        await this.loadProfile();
      }
    },

    async changeActiveProfile() {
      if (!this.activeProfileId) {
        this.currentProfile = null;
        this.servers = [];
        this.rules = [];
        this.presets = [];
        this.clients = [];
        this.clientConfigs = [];
        return;
      }

      await this.api(`/api/profiles/${this.activeProfileId}`, {
        method: 'PUT',
        body: JSON.stringify({ is_active: true }),
      });
      await this.loadProfiles();
      await this.loadProfile();
    },

    async loadProfile() {
      if (!this.activeProfileId) return;
      const pid = this.activeProfileId;
      this.currentProfile = await this.api(`/api/profiles/${pid}`);
      this.servers = await this.api(`/api/servers?profile_id=${pid}`);
      this.rules = await this.api(`/api/routing/rules?profile_id=${pid}`);
      this.presets = await this.api(`/api/routing/presets?profile_id=${pid}`);
      this.clients = await this.api(`/api/clients?profile_id=${pid}`);
      this.stealth = await this.api(`/api/clients/stealth?profile_id=${pid}`);
      try {
        this.clientConfigs = await this.api(`/api/clients/configs?profile_id=${pid}`, { silent: true });
      } catch {
        this.clientConfigs = [];
      }
    },

    async loadTelegramSettings() {
      this.telegramSettings = await this.api('/api/settings/telegram');
      this.telegramContacts = await this.api('/api/settings/telegram-contacts');
    },

    async saveTelegramSettings() {
      this.telegramSettings = await this.api('/api/settings/telegram', {
        method: 'PUT',
        body: JSON.stringify(this.telegramSettings),
      });
      this.showAlert('Telegram settings saved.', 2000);
    },

    async createTelegramContact() {
      if (!this.newContact.name.trim() || !this.newContact.chat_id.trim()) return;
      await this.api('/api/settings/telegram-contacts', {
        method: 'POST',
        body: JSON.stringify(this.newContact),
      });
      this.newContact = { name: '', chat_id: '' };
      this.showContactForm = false;
      this.telegramContacts = await this.api('/api/settings/telegram-contacts');
    },

    async deleteTelegramContact(id) {
      await this.api(`/api/settings/telegram-contacts/${id}`, { method: 'DELETE' });
      this.telegramContacts = await this.api('/api/settings/telegram-contacts');
    },

    async updateClientTelegram(client, chatId) {
      await this.api(`/api/clients/${client.id}`, {
        method: 'PUT',
        body: JSON.stringify({ telegram_chat_id: chatId }),
      });
      this.clients = await this.api(`/api/clients?profile_id=${this.activeProfileId}`);
    },

    async testTelegram() {
      if (!this.activeProfileId) {
        this.showAlert('Select a profile first.', 2500);
        return;
      }
      await this.api(`/api/settings/telegram/test?profile_id=${this.activeProfileId}`, {
        method: 'POST',
      });
      this.showAlert('Telegram test message sent.', 2500);
    },

    openNewProfile() {
      this.newProfile = { name: '', description: '', install_mode: 'cascade' };
      this.showNewProfile = true;
    },

    activeProfile() {
      return this.currentProfile || this.profiles.find(p => String(p.id) === String(this.activeProfileId)) || null;
    },

    isSingleMode() {
      return this.activeProfile()?.install_mode === 'single';
    },

    visibleTiers() {
      return this.isSingleMode() ? ['ru'] : ['ru', 'eu', 'us'];
    },

    serverTierOptions() {
      if (this.isSingleMode()) {
        return [{ value: 'ru', label: 'Single server' }];
      }
      return [
        { value: 'ru', label: 'RU (Entry)' },
        { value: 'eu', label: 'EU' },
        { value: 'us', label: 'US' },
      ];
    },

    async createProfile() {
      const profile = {
        name: this.newProfile.name.trim(),
        description: this.newProfile.description.trim(),
        install_mode: this.newProfile.install_mode,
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
      this.newProfile = { name: '', description: '', install_mode: 'cascade' };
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
      this.currentProfile = null;
      this.servers = [];
      this.rules = [];
      this.clients = [];
      await this.loadProfiles();
    },

    async saveProfileMode() {
      const profile = this.activeProfile();
      if (!profile) {
        return;
      }

      await this.api(`/api/profiles/${profile.id}`, {
        method: 'PUT',
        body: JSON.stringify({ install_mode: profile.install_mode }),
      });

      await this.loadProfiles();
      await this.loadProfile();
      this.showAlert('Тип установки сохранен.', 2000);
    },

    // ── Servers ──
    serversByTier(tier) {
      return this.servers.filter(s => s.tier === tier);
    },

    tierLabel(t) {
      if (this.isSingleMode() && t === 'ru') {
        return 'Single server';
      }
      return { ru: 'RU (Россия)', eu: 'EU (Европа)', us: 'US (США)' }[t] || t;
    },

    openNewServer() {
      this.editingServer = null;
      this.serverForm = _emptyServer(this.isSingleMode() ? 'ru' : 'eu');
      if (this.isSingleMode()) {
        this.serverForm.is_primary = true;
      }
      this.showServerForm = true;
    },

    editServer(s) {
      this.editingServer = s;
      this.serverForm = { ...s, ssh_password: '' };
      this.showServerForm = true;
    },

    async saveServer() {
      const pid = this.activeProfileId;
      const payload = { ...this.serverForm };
      if (this.isSingleMode()) {
        payload.tier = 'ru';
        payload.is_primary = true;
        payload.fallback_order = 0;
      }
      if (this.editingServer) {
        await this.api(`/api/servers/${this.editingServer.id}`, {
          method: 'PUT',
          body: JSON.stringify(payload),
        });
      } else {
        await this.api('/api/servers', {
          method: 'POST',
          body: JSON.stringify({ ...payload, profile_id: pid }),
        });
      }
      this.showServerForm = false;
      this.editingServer = null;
      this.serverForm = _emptyServer(this.isSingleMode() ? 'ru' : 'eu');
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
      if (this.isSingleMode()) {
        this.showAlert('Routing rules are ignored in single-server mode.', 2500);
        return;
      }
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

    async applyRouting() {
      if (!this.activeProfileId) return;
      this.applyRoutingLoading = true;
      this.routingPushState = { status: 'running' };
      try {
        await this.api(`/api/deploy/apply-routing?profile_id=${this.activeProfileId}`, { method: 'POST' });
        this._pollRoutingStatus();
      } catch (_) {
        this.applyRoutingLoading = false;
        this.routingPushState = { status: 'error', error: 'Не удалось запустить' };
      }
    },

    async checkSingleDomain() {
      const domain = this.domainCheckInput.trim();
      if (!domain || !this.activeProfileId) return;
      this.domainCheckLoading = true;
      this.domainCheckResult = null;
      try {
        this.domainCheckResult = await this.api(
          `/api/monitor/check-domain?profile_id=${this.activeProfileId}&domain=${encodeURIComponent(domain)}`
        );
      } finally {
        this.domainCheckLoading = false;
      }
    },

    async _pollRoutingStatus() {
      const pid = this.activeProfileId;
      const poll = async () => {
        try {
          const state = await fetch(`/api/deploy/routing-status?profile_id=${pid}`).then(r => r.json());
          this.routingPushState = state;
          if (state.status === 'running') {
            setTimeout(poll, 2000);
          } else {
            this.applyRoutingLoading = false;
            if (state.status === 'error') this.showRoutingError = true;
          }
        } catch (_) {
          this.applyRoutingLoading = false;
        }
      };
      setTimeout(poll, 1500);
    },

    async activatePreset(name) {
      if (this.isSingleMode()) {
        this.showAlert('Routing presets are available only in cascade mode.', 2500);
        return;
      }
      const res = await this.api(`/api/routing/presets/${name}/activate?profile_id=${this.activeProfileId}`, { method: 'POST' });
      this.rules = await this.api(`/api/routing/rules?profile_id=${this.activeProfileId}`);
      this.presets = await this.api(`/api/routing/presets?profile_id=${this.activeProfileId}`);
      if (res.rules_created === 0) {
        this.showAlert('Этот пресет уже применён.', 2000);
      }
    },

    async deactivatePreset(name) {
      await this.api(
        `/api/routing/presets/${name}/deactivate?profile_id=${this.activeProfileId}`,
        { method: 'DELETE' }
      );
      this.rules = await this.api(`/api/routing/rules?profile_id=${this.activeProfileId}`);
      this.presets = await this.api(`/api/routing/presets?profile_id=${this.activeProfileId}`);
    },

    async toggleAdblock() {
      if (this.isSingleMode()) { this.alertMsg = 'Недоступно в одиночном режиме.'; return; }
      if (this.isPresetActive('adblock')) {
        await this.deactivatePreset('adblock');
      } else {
        await this.activatePreset('adblock');
      }
    },

    async addBlockDomain() {
      const val = this.adblockForm.value.trim();
      if (!val) return;
      await this.api('/api/routing/rules', {
        method: 'POST',
        body: JSON.stringify({
          profile_id: this.activeProfileId,
          name: `Block: ${val}`,
          rule_type: 'domain',
          value: val,
          target: 'block',
          priority: 10,
          preset_source: '',
        }),
      });
      this.adblockForm.value = '';
      this.showAdblockForm = false;
      this.rules = await this.api(`/api/routing/rules?profile_id=${this.activeProfileId}`);
    },

    async activateAllPresets() {
      if (this.isSingleMode()) {
        this.showAlert('Routing presets are available only in cascade mode.', 2500);
        return;
      }
      const res = await this.api(`/api/routing/presets/activate-all?profile_id=${this.activeProfileId}`, { method: 'POST' });
      this.rules = await this.api(`/api/routing/rules?profile_id=${this.activeProfileId}`);
      this.presets = await this.api(`/api/routing/presets?profile_id=${this.activeProfileId}`);
      this.showAlert(`Пресеты применены. Добавлено правил: ${res.rules_created}`, 3000);
    },

    async clearAllRules() {
      if (this.isSingleMode()) {
        this.showAlert('Routing rules are ignored in single-server mode.', 2500);
        return;
      }
      if (!confirm('Удалить все правила из пресетов? Ручные правила будут сохранены.')) return;
      const res = await this.api(`/api/routing/rules?profile_id=${this.activeProfileId}`, { method: 'DELETE' });
      this.rules = await this.api(`/api/routing/rules?profile_id=${this.activeProfileId}`);
      this.presets = await this.api(`/api/routing/presets?profile_id=${this.activeProfileId}`);
      this.showAlert(`Удалено правил из пресетов: ${res.rules_removed}`, 2500);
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

    async sendClientToTelegram(cc) {
      await this.api(`/api/clients/${cc.client_id}/send-telegram`, {
        method: 'POST',
      });
      this.showAlert('Данные клиента отправлены в Telegram.', 2500);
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
      const message = this.isSingleMode()
        ? 'Запустить установку одиночного сервера?'
        : 'Запустить полный деплой каскада?';
      if (!confirm(message)) return;
      await this.api(`/api/deploy?profile_id=${this.activeProfileId}`, { method: 'POST' });
      this.showAlert('Деплой запущен. Перейдите во вкладку Деплой для отслеживания.');
      this.tab = 'deploy';
      setTimeout(() => this.loadDeployStatus(), 3000);
    },

    async loadDeployStatus() {
      const prevStatus = this.deployStatus.deploy?.status;
      this.deployStatus = await this.api(`/api/deploy/status?profile_id=${this.activeProfileId}`);
      const newStatus = this.deployStatus.deploy?.status;
      // Reload client configs after successful deploy
      if (prevStatus === 'running' && newStatus === 'success') {
        try {
          this.clientConfigs = await this.api(`/api/clients/configs?profile_id=${this.activeProfileId}`, { silent: true });
        } catch { /* ignore */ }
      }
      // Auto-refresh if running
      if (newStatus === 'running') {
        setTimeout(() => this.loadDeployStatus(), 5000);
      }
    },

    // ── Monitor ──
    async loadMonitorStats() {
      this.monitorStats = await this.api(`/api/monitor/stats?profile_id=${this.activeProfileId}`);
    },

    async runTrafficCheck() {
      if (!this.activeProfileId) return;
      this.trafficCheckLoading = true;
      try {
        this.trafficCheck = await this.api(`/api/monitor/traffic-check?profile_id=${this.activeProfileId}`);
      } finally {
        this.trafficCheckLoading = false;
      }
    },

    tierBadge(t) {
      return { direct: 'badge-green', ru: 'badge-green', eu: 'badge-blue', us: 'badge-yellow', block: 'badge-red' }[t] || '';
    },

    monitorStatusClass(vpn) {
      if (!vpn) return 'badge-yellow';
      if (vpn.running) return 'badge-green';
      if (vpn.installed) return 'badge-red';
      return 'badge-yellow';
    },

    formatTraffic(bytes) {
      const value = Number(bytes || 0);
      if (!Number.isFinite(value) || value <= 0) {
        return '0 B';
      }
      const units = ['B', 'KB', 'MB', 'GB', 'TB'];
      let size = value;
      let index = 0;
      while (size >= 1024 && index < units.length - 1) {
        size /= 1024;
        index += 1;
      }
      const digits = size >= 100 || index === 0 ? 0 : size >= 10 ? 1 : 2;
      return `${size.toFixed(digits)} ${units[index]}`;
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

function _emptyServer(tier = 'eu') {
  return {
    name: '', tier, host: '', domain: '', payment_url: '',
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
