import { photoSession } from './firstUse';

// Keep the tour's vocabulary outside production controls.
const selectors: Record<string, string> = {
  detected: '.welcome .harness-status',
  installer: '.welcome .harness-card-uninstalled',
  album: '.project-block:first-child',
  importedChat: `.sidebar-row[data-branch-id="${photoSession.session_id}"]`,
  summary: '.welcome section',
  sessionDialog: '.curio-modal-panel',
  install: '[data-first-install]',
  projects: '[data-first-projects]',
  sessions: '.project-list .session-button',
  selectAll: '[role="dialog"] .recent-picker + button',
  confirm: '.curio-modal-panel > :last-child button:last-child',
  importBatch: '.project-list ~ div:last-of-type button:last-child',
  source: '.sidebar-row[data-branch-id="source"]',
  client: '.sidebar-row[data-branch-id="client"]',
  advisor: '.sidebar-row[data-branch-id="advisor"]',
  artist: '.sidebar-row[data-branch-id="artist"]',
  drawer: '[data-sidebar-trigger]',
  picker: 'button:has(.machine-picker-icon)',
  drop: '[data-testid="composer-box"]',
  send: '[data-testid="composer-send-button"]',
  tools: '[data-right-sidebar-trigger]',
  close: '[data-right-sidebar-trigger]',
  files: '[role=tab][id$=files1]',
  terminal: '[role=tab][id$=terminal1]',
  git: '[role=tab][id$=git1]',
  materials: '[role=tab][id$=materials1]',
  code: '.file-tree-scroll button[title^="oxygen.ts"]',
  test: '.file-tree-scroll button[title^="search.test.ts"]',
  change: 'button[title="src/oxygen.ts"]',
  reference: '[data-testid="material-toggle-focus"]',
  all: '.device-menu > .pick:first-child',
  mac: '.device-menu > .pick:nth-child(2)',
  linux: '.device-menu div .pick',
};
export function locateControl(root: HTMLElement, target: string, phone: boolean) {
  const frame = root.querySelector<HTMLIFrameElement>(
    (phone ? '.handset' : '.computer') + ' iframe',
  );
  const doc = frame?.contentDocument;
  if (!doc) return null;
  if (phone && target === 'picker') return doc.querySelector('[data-sidebar-drawer] button[title]');
  return doc.querySelector(selectors[target] ?? `[data-testid="${CSS.escape(target)}"]`);
}
