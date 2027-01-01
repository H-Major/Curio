export interface QuestionQuote {
  text: string;
  note: string;
}

// Keep the draft, queued message and submitted question identical and readable as plain text.
// Prefix every selected line so an empty line or a note inside the selection stays quoted.
const heading = '【引用原文】\n';
const noteLabel = '补充：';

export function formatQuestion(quotes: QuestionQuote[], body: string): string {
  const blocks = quotes.map(({ text, note }) =>
    heading + '> ' + text.replaceAll('\n', '\n> ') + (note ? '\n' + noteLabel + note : ''),
  );
  if (body) blocks.push(body);
  return blocks.join('\n\n');
}

export function splitQuestion(question: string) {
  const quotes: QuestionQuote[] = [];
  let body = question;
  while (body.startsWith(heading)) {
    const end = body.indexOf('\n\n');
    const lines = body.slice(heading.length, end < 0 ? undefined : end).split('\n');
    const note = lines.at(-1)?.startsWith(noteLabel) ? lines.pop()!.slice(noteLabel.length) : '';
    if (!lines.length || !lines.every((line) => line.startsWith('> '))) break;
    quotes.push({ text: lines.map((line) => line.slice(2)).join('\n'), note });
    body = end < 0 ? '' : body.slice(end + 2);
  }
  return { quotes, body };
}
