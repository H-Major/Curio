// Keep the tour's vocabulary outside production controls.
const selectors: Record<string, string> = {
  source: '.sidebar-row[data-branch-id="source"]',
  client: '.sidebar-row[data-branch-id="client"]',
  drawer: '[data-sidebar-trigger]',
  picker: 'button:has(.machine-picker-icon)',
  drop: '[data-testid="composer-box"]',
  send: '[data-testid="composer-send-button"]',
  tools: '.workspace-header button:has(.lucide-panel-right)',
  close: '.workspace-header button:has(.lucide-panel-right)',
  files: '[role=tab][id$=files1]',
  terminal: '[role=tab][id$=terminal1]',
  git: '[role=tab][id$=git1]',
  materials: '[role=tab][id$=materials1]',
  code: '.file-tree-scroll button[title^="search.ts"]',
  test: '.file-tree-scroll button[title^="search.test.ts"]',
  change: 'button[title="src/search.ts"]',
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
