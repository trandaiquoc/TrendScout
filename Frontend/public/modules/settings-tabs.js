const TAB_SELECTOR = '[data-settings-tab]';
const PANEL_SELECTOR = '[data-settings-panel]';

export function setSettingsTab(tabName, { focus = false } = {}) {
  const tab = document.querySelector(`${TAB_SELECTOR}[data-settings-tab="${tabName}"]`);
  const panel = document.querySelector(`${PANEL_SELECTOR}[data-settings-panel="${tabName}"]`);
  if (!tab || !panel || tab.hidden) return false;

  document.querySelectorAll(TAB_SELECTOR).forEach((item) => {
    const selected = item === tab;
    item.setAttribute('aria-selected', String(selected));
    item.tabIndex = selected ? 0 : -1;
  });
  document.querySelectorAll(PANEL_SELECTOR).forEach((item) => {
    item.hidden = item !== panel;
  });
  if (focus) tab.focus();
  return true;
}

export function setSettingsScheduleAvailable(available) {
  const tab = document.querySelector('[data-settings-tab="schedule"]');
  const panel = document.querySelector('[data-settings-panel="schedule"]');
  if (!tab || !panel) return;
  tab.hidden = !available;
  if (!available && tab.getAttribute('aria-selected') === 'true') setSettingsTab('display');
}

export function initializeSettingsTabs() {
  const tabs = [...document.querySelectorAll(TAB_SELECTOR)];
  if (!tabs.length) return;
  tabs.forEach((tab, index) => {
    tab.addEventListener('click', () => setSettingsTab(tab.dataset.settingsTab));
    tab.addEventListener('keydown', (event) => {
      if (!['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key)) return;
      event.preventDefault();
      const available = tabs.filter((item) => !item.hidden);
      const selected = available.indexOf(tab);
      const next = event.key === 'Home' ? 0 : event.key === 'End' ? available.length - 1
        : (selected + (event.key === 'ArrowRight' ? 1 : available.length - 1)) % available.length;
      setSettingsTab(available[next].dataset.settingsTab, { focus: true });
    });
  });
  setSettingsTab('display');
}
