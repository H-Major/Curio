import type MarkdownIt from 'markdown-it';

// 提取代码块和公式会改变行号，在原始列表中记录 UTF-16 偏移，避免按文案或顺序匹配。
export function indexMarkdownTasks(md: MarkdownIt, source: string) {
  if (!/\[[ xX]\]/.test(source)) return;
  const tokens: ReturnType<MarkdownIt['parse']> = [];
  md.block.parse(source.replace(/\r\n?/g, '\n'), md, {}, tokens);
  const starts = [0];
  for (const newline of source.matchAll(/\r\n?|\n/g))
    starts.push(newline.index + newline[0].length);

  let prefix = 'CURIOTASK';
  while (source.includes(prefix)) prefix += prefix;
  const parts: string[] = [];
  let cursor = 0;
  for (const [i, item] of tokens.entries()) {
    if (item.type !== 'list_item_open' || !item.map) continue;
    const body = tokens[i + 2];
    const line = item.map[0];
    if (
      tokens[i + 1]?.type !== 'paragraph_open' ||
      body?.type !== 'inline' ||
      body.map?.[0] !== line ||
      !/^\[[ xX]\](?:\s|$)/.test(body.content)
    )
      continue;
    // 引用、缩进与列表前缀之后的第一个方括号必须和原文标记一致。
    const start = starts[line];
    const bracket = source.indexOf('[', start);
    if (
      bracket < cursor ||
      bracket >= (starts[line + 1] ?? source.length) ||
      source.slice(bracket, bracket + 3) !== body.content.slice(0, 3)
    )
      continue;
    parts.push(source.slice(cursor, bracket), prefix + (bracket + 1) + 'END');
    cursor = bracket + 3;
  }
  if (!cursor) return;
  parts.push(source.slice(cursor));

  const marker = new RegExp(prefix + '(\\d+)END', 'g');
  const restore = (text: string) =>
    text.replace(marker, (match, offset: string) => {
      const original = source.slice(Number(offset) - 1, Number(offset) + 2);
      return /^\[[ xX]\]$/.test(original) ? original : match;
    });
  const leading = new RegExp('^' + prefix + '(\\d+)END');
  function apply(parsed: ReturnType<MarkdownIt['parse']>) {
    for (const [i, item] of parsed.entries()) {
      if (item.type !== 'list_item_open' || parsed[i + 1]?.type !== 'paragraph_open') continue;
      const body = parsed[i + 2];
      const first = body?.children?.[0];
      if (first?.type !== 'text') continue;
      const match = leading.exec(body.content);
      if (!match || !first.content.startsWith(match[0])) continue;
      item.attrSet('data-task-offset', match[1]);
      first.content = first.content.slice(match[0].length).trimStart();
    }
  }
  return { text: parts.join(''), apply, restore };
}
