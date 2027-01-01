import type {
  AccountHarnessV2,
  BranchDetail,
  BranchTurn,
  Project,
  SessionLabel,
  SessionMessage,
  TreeSummary,
} from '@/types/api';
import {
  apiProject,
  backend,
  exchange,
  frontend,
  pagination,
  projects,
  requests,
  uiProject,
} from '@/components/intro/conversation';
import { demoHarnesses } from '@/components/intro/harnesses';
import { sharedSessionMessage } from '@/lib/sessionMessages';
import { activity, type Scene } from '@/components/intro/previewTour';

const timestamp = '2026-12-01T10:00:00Z';
const dates = { created_at: timestamp, updated_at: timestamp };
type Translate = (text: string) => string;

export function catalog(modelScene: boolean): AccountHarnessV2[] {
  return demoHarnesses.map((h) => ({
    ...h,
    harness_id: h.icon_key,
    features: h.features as AccountHarnessV2['features'],
    global_enabled: true,
    personal_enabled: true,
    available: true,
    development_available: true,
    connection_status: 'connected',
    auth_status: 'authenticated',
    auth_account: null,
    connection_message: null,
    reason: null,
    files: null,
    checked_at: timestamp,
    supported_usage_fields: { context: false, five_hour: false, week: false },
    default_model: h.models[0].id,
    default_effort: 'medium',
    models: h.models.map((m, i) => {
      const label = !modelScene && i === 1 && h.icon_key === 'opencode' ? frontend.model : m.label;
      return {
        ...m,
        efforts:
          label === frontend.model
            ? [...m.efforts, { value: 'medium', label: '中（medium）' }]
            : m.efforts,
        id: label,
        label,
        native_id: label,
        supports_title: true,
        supports_summary: true,
      };
    }),
  }));
}

export function directoryRows(scene: Scene, tr: Translate) {
  return projects.map((p) => {
    const count = p.sessions.length;
    const project: Project = {
      ...dates,
      id: p.name,
      title: p.name,
      state: 'active',
      archived_at: null,
      icon_color: p.icon_color,
      tree_count: count,
      branch_count: count,
      development: { id: p.name, path: '/Users/mia/Projects/' + p.name, environment: 'local' },
    };
    const trees = p.sessions.map((session, index): TreeSummary => {
      const id = session === frontend ? 'client' : session === backend ? 'source' : p.name + index;
      const light =
        index === 0 && (session === frontend || session === backend) && activity(scene, p.host);
      const title = tr(session.title);
      return {
        ...dates,
        project_id: p.name,
        id,
        title,
        root_branch_id: id,
        revision: 1,
        branch_count: 1,
        root: {
          ...dates,
          id,
          tree_id: id,
          title,
          depth: 0,
          parent_branch_id: null,
          source_message_version_id: null,
          sidebar_model: session.model,
          last_visible_status: null,
          unread: light && light.unread_completed ? 'completed' : null,
          active_run:
            light && light.generating
              ? {
                  run_id: id,
                  status: 'running',
                  visible_status: 'running',
                  has_pending_approval: false,
                }
              : null,
        },
      };
    });
    return { project, trees, host: p.host };
  });
}

function label(chat: typeof pagination.documentation, project: typeof apiProject, tr: Translate) {
  return {
    name: tr(chat.title),
    remote_device: project.host,
    project: project.name,
    icon_color: project.icon_color,
    model: { native_id: chat.model },
  };
}
export function reference(tr: Translate) {
  return {
    ...label(backend, apiProject, tr),
    address: 'linux:source',
    device: apiProject.host,
    tree_id: 'source',
    project_id: apiProject.name,
    updated_at: timestamp,
  };
}

export function conversation(
  scene: Scene,
  linux: boolean,
  paging: boolean,
  tr: Translate,
): BranchDetail {
  const story = paging ? pagination : { frontend, backend, exchange };
  const id = linux ? 'source' : 'client';
  const chat = linux ? story.backend : story.frontend;
  const harness_id = linux ? 'codex' : 'opencode';
  const turns: BranchTurn[] = [];
  function turn(
    question: string,
    text: string,
    note?: SessionMessage,
    sent_messages?: SessionMessage[],
  ) {
    const key = id + '-' + turns.length;
    const answer = key + '-answer';
    turns.push({
      question_message_id: key,
      question_version_id: key,
      question_text: question,
      question_created_at: timestamp,
      question_files: note && {
        question_version_id: key,
        session_message: note,
        attachments: [],
        focus_attachment_ids: [],
      },
      can_regenerate: true,
      regenerate_disabled_reason: null,
      active_answer_version_id: answer,
      answer_versions: [
        {
          id: answer,
          message_id: key,
          branch_id: id,
          role: 'assistant',
          version_index: 1,
          raw_text: text,
          normalized_text: text,
          normalization_version: 1,
          model: chat.model,
          effort: chat.effort,
          harness_id,
          search_enabled: false,
          status: 'completed',
          error: null,
          run_id: null,
          created_at: timestamp,
          anchors: [],
          sent_messages,
        },
      ],
    });
  }
  const client = label(frontend, uiProject, tr);
  const server = label(backend, apiProject, tr);
  const docs = { ...label(pagination.documentation, apiProject, tr), remote_device: undefined };
  const note = (
    peer: SessionLabel,
    direction: 'sent' | 'received',
    content: string,
  ): SessionMessage => ({
    ...peer,
    direction,
    content: tr(content),
    references: [],
  });
  const [question, reply] = story.exchange;
  turn(
    tr(chat.question),
    tr(chat.answer),
    paging && linux ? sharedSessionMessage([docs]) : undefined,
  );
  if (!linux && scene.asked) {
    turn(
      tr(story.frontend.followUp),
      scene.acknowledgment,
      sharedSessionMessage([server]),
      scene.sent ? [note(server, 'sent', question)] : [],
    );
    if (scene.replied) turn('', scene.result, note(server, 'received', reply));
  } else if (linux && scene.sent) {
    const lines = requests
      .slice(0, scene.requestCount)
      .map(
        ({ path, status }, i) =>
          ' `GET ' +
          path +
          '` → **' +
          (scene.pending && i === scene.requestCount - 1 ? '…' : status) +
          '**',
      );
    const sent = scene.replied ? [note(client, 'sent', reply)] : [];
    turn(
      '',
      [scene.check, ...lines].join('\n\n'),
      note(client, 'received', question),
      paging ? (scene.reviewSent ? [note(docs, 'sent', pagination.review[0])] : []) : sent,
    );
    if (scene.reviewReceived) turn('', '', note(docs, 'received', pagination.review[1]), sent);
  }
  return {
    id,
    tree_id: id,
    parent_branch_id: null,
    title: tr(chat.title),
    harness_id,
    next_model: chat.model,
    next_effort: chat.effort,
    revision: 1,
    session_generation: 1,
    current_tip_version_id: turns.at(-1)!.active_answer_version_id,
    source: null,
    turns,
    active_run: null,
  };
}
