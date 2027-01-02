import type {
  AccountHarnessV2,
  BranchDetail,
  Project,
  SessionLabel,
  SessionMessage,
  TreeSummary,
} from '@/types/api';
import {
  agentChats,
  agentMessages,
  frontend,
  requests,
  type AgentId,
  type Session,
  type Story,
} from '@/components/intro/conversation';
import { importProjects, photoHistory, photoSession } from './firstUse';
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

export function directoryRows(story: Story, scene: Scene, tr: Translate, firstUse = false) {
  const projects = firstUse
    ? importProjects(tr).map((item) => ({ ...item, host: story.local.host }))
    : [story.local, story.remote, ...(story.extra ? [story.extra] : [])];
  const responding = scene.messageCount ? agentMessages[scene.messageCount - 1].to : 'client';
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
      development: {
        id: p.name,
        path: 'candidate' in p ? p.candidate.path : '/Users/mia/Projects/' + p.name,
        environment: 'local',
      },
    };
    const trees = p.sessions.map((session, index): TreeSummary => {
      const main = !firstUse && index === 0 && p !== story.extra;
      const sessionId = 'session_id' in session ? session.session_id : p.name + index;
      const agent = 'agent' in session && session.agent;
      const id = agent || (main ? (p === story.local ? 'client' : 'source') : sessionId);
      const light = agent
        ? {
            generating: scene.asked && !scene.done && responding === agent,
            unread_completed: false,
          }
        : main && activity(scene, p.host);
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

function label(
  chat: Session,
  project: Omit<Story['local'], 'sessions'>,
  tr: Translate,
  host?: string,
) {
  return {
    name: tr(chat.title),
    remote_device: project.host === host ? undefined : project.host,
    project: project.name,
    icon_color: project.icon_color,
    model: { native_id: chat.model },
  };
}
export function reference({ remote }: Story, tr: Translate) {
  return {
    ...label(remote.sessions[0], remote, tr),
    address: 'linux:source',
    device: remote.host,
    tree_id: 'source',
    project_id: remote.name,
    updated_at: timestamp,
  };
}

function newConversation(
  id: string,
  chat: Session & { effort: string | null },
  harness_id: string,
  tr: Translate,
) {
  const branch: BranchDetail = {
    id,
    tree_id: id,
    parent_branch_id: null,
    title: tr(chat.title),
    harness_id,
    next_model: chat.model,
    next_effort: chat.effort,
    revision: 1,
    session_generation: 1,
    current_tip_version_id: null,
    source: null,
    turns: [],
    active_run: null,
  };
  function turn(
    question: string,
    text: string,
    note?: SessionMessage,
    sent_messages?: SessionMessage[],
  ) {
    const key = id + '-' + branch.turns.length;
    const answer = key + '-answer';
    branch.current_tip_version_id = answer;
    branch.turns.push({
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
  return { branch, turn, note };
}

export function importedConversation(tr: Translate) {
  const { session_id, harness_id } = photoSession;
  const { branch, turn } = newConversation(
    session_id,
    { ...photoSession, effort: 'medium' },
    harness_id,
    tr,
  );
  for (const entry of photoHistory) turn(tr(entry.question), tr(entry.answer));
  return branch;
}

export function agentConversation(scene: Scene, tr: Translate) {
  const id = scene.agent;
  const chat = agentChats[id];
  const { branch, turn, note } = newConversation(
    id,
    chat,
    id === 'source' ? 'codex' : 'opencode',
    tr,
  );
  const peer = (other: AgentId) =>
    label(agentChats[other], agentChats[other].project, tr, chat.project.host);
  const messages = agentMessages.slice(0, scene.messageCount);

  // Each received message starts one turn. Restore earlier turns when revisiting a chat.
  function exchange(index: number, received: SessionMessage | undefined, question = '') {
    if (index === agentMessages.length) return turn(question, scene.result, received);
    const sent = messages[index];
    turn(
      question,
      sent ? tr(sent.lead ?? '') : scene.acknowledgment,
      received,
      sent ? [note(peer(sent.to), 'sent', sent.text)] : [],
    );
  }

  turn(
    tr(chat.question),
    tr(chat.answer),
    'contact' in chat ? sharedSessionMessage([peer(chat.contact)]) : undefined,
  );
  if (id === 'client' && scene.asked) {
    exchange(0, sharedSessionMessage([peer('source')]), tr(agentChats.client.followUp));
  }
  messages.forEach((message, index) => {
    if (message.to === id) exchange(index + 1, note(peer(message.from), 'received', message.text));
  });
  return branch;
}

export function conversation(
  scene: Scene,
  linux: boolean,
  story: Story,
  tr: Translate,
): BranchDetail {
  const { local, remote } = story;
  const id = linux ? 'source' : 'client';
  const chat = (linux ? remote : local).sessions[0];
  const { branch, turn, note } = newConversation(id, chat, linux ? 'codex' : 'opencode', tr);
  const client = label(local.sessions[0], local, tr);
  const server = label(remote.sessions[0], remote, tr);
  const [question, reply] = story.exchange ?? [];
  turn(tr(chat.question), tr(chat.answer));
  if (!linux && scene.asked && chat.followUp) {
    turn(
      tr(chat.followUp),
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
    turn('', [scene.check, ...lines].join('\n\n'), note(client, 'received', question), sent);
  }
  return branch;
}
