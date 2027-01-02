// Importing this tiny entry in the host resolves its fingerprinted URL. The
// workspace itself runs only in the embedded document, with its own Vue runtime.
import type { StoryId } from '@/components/intro/conversation';
import type { FirstUseFrame } from './firstUse';
import type { Scene } from '@/components/intro/previewTour';

export interface DemoState {
  scene: Scene;
  mobile?: boolean;
  host?: string;
  localOnly?: boolean;
  story?: StoryId;
  firstUse?: FirstUseFrame;
  model?: { id: string; page: 'model' | 'harness' | null };
  tools?: {
    playing: boolean;
    narrow: boolean;
    tab: 'files' | 'terminal' | 'git' | 'materials';
    opened: boolean;
    command: string;
    passed: boolean;
    diff: boolean;
    referenced: boolean;
  };
  english?: boolean;
}
export const frameUrl = import.meta.url;
export interface DemoFrame extends HTMLIFrameElement {
  renderDemo?: (state: DemoState) => void;
  disposeDemo?: () => void;
}
const frame = window.frameElement as DemoFrame | null;
if (frame?.hasAttribute('data-curio-preview') && location.href === 'about:srcdoc') {
  void import('./mount').then(({ mountDemo }) => {
    if (frame.isConnected) mountDemo(frame);
  });
}
