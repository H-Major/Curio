import type { ResponseVerbosity } from './api';
import type { Field } from './timeline';
export interface SideQuote {
  branch_id: string;
  version: string;
  text: string;
}
export interface SideDraft {
  harness_id: string;
  model: string;
  effort: string | null;
  verbosity: ResponseVerbosity;
  quotes: SideQuote[];
  question: string;
}
export interface SideFile {
  id: string;
  name: string;
  turn_id?: string | null;
}
export interface SideTurn {
  id: string;
  operation: string;
  input: SideDraft;
  answer: string;
  steps: string[];
  status: 'running' | 'completed' | 'failed' | 'cancelled' | 'interrupted';
  error: string | null;
}
export interface SideView {
  id: string;
  branch_id: string;
  revision: number;
  draft: Partial<SideDraft>;
  origin: null | { number: number; running: boolean; version: string };
  turns: SideTurn[];
  files: SideFile[];
}
export interface SideQuestion {
  id: string;
  title: string;
  text: boolean;
  detail?: string;
  command?: string;
  warning?: string;
  options: Field['choices'];
  fields?: Field[];
}
export type SideProgress =
  | { done: true; turn: SideTurn }
  | {
      done?: false;
      after: string;
      offset: number;
      end: number;
      text: string;
      steps: string[];
      questions: SideQuestion[];
    };
export type SideRequest = <T>(
  method: 'GET' | 'POST' | 'PATCH' | 'DELETE' | 'PUT',
  path: string,
  body?: object,
  signal?: AbortSignal,
) => Promise<T>;
