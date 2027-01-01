/** Only scalar values cross visits. The message DOM is recreated on navigation. */
export interface MessageAnchor {
  question: string;
  index: number;
  offset: number;
  rowOffset: number;
  answer?: string;
}

export interface MessagePosition {
  top: number;
  bottom: boolean;
  anchor?: MessageAnchor;
}

const blocks = '[data-testid="question-bubble"], .curio-prose > *';
const rows = '[data-question-version]';

export function firstVisible(el: HTMLElement): MessageAnchor | undefined {
  const top = el.getBoundingClientRect().top;
  for (const row of el.querySelectorAll<HTMLElement>(rows)) {
    const bounds = row.getBoundingClientRect();
    if (bounds.bottom <= top) continue;
    const choices = Array.from(row.querySelectorAll<HTMLElement>(blocks));
    const index = choices.findIndex((b) => b.getBoundingClientRect().bottom > top);
    return {
      question: row.dataset.questionVersion!,
      answer: row.dataset.versionId,
      index,
      offset: (choices[index] ?? row).getBoundingClientRect().top - top,
      rowOffset: bounds.top - top,
    };
  }
}

export function positionTop(el: HTMLElement, position: MessagePosition) {
  if (position.bottom) return el.scrollHeight - el.clientHeight;
  const { anchor } = position;
  if (!anchor) return position.top;
  for (const row of el.querySelectorAll<HTMLElement>(rows)) {
    if (row.dataset.questionVersion !== anchor.question) continue;
    const block =
      row.dataset.versionId === anchor.answer && anchor.index >= 0
        ? row.querySelectorAll<HTMLElement>(blocks)[anchor.index]
        : undefined;
    const offset = (block ?? row).getBoundingClientRect().top - el.getBoundingClientRect().top;
    return el.scrollTop + offset - (block ? anchor.offset : anchor.rowOffset);
  }
  return position.top;
}
