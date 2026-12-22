import { describe, expect, it } from 'vitest';
import {
  DEFAULT_MAX_FILE_BYTES,
  classifyAttachmentCategory,
  evaluateSendGate,
  extractFileExtension,
  formatFileSize,
  generateClipboardImageName,
  parseAttachmentCitationHref,
  renderMarkdownSync,
  resolveEffectivePreviewKind,
  truncateFilenameMiddle,
  validateCandidateFiles,
} from '@/engine';
import { extractPlainTextFromMarkdown } from '@/engine/textModel';
import type { FilesCapability } from '@/types/api';

const FULL_CAP: FilesCapability = {
  enabled: true,
  max_new_files: 10,
  max_file_bytes: DEFAULT_MAX_FILE_BYTES,
  reader_ready: true,
  ocr_ready: true,
  read_events: false,
  extensions: [
    'txt',
    'md',
    'json',
    'xml',
    'yaml',
    'yml',
    'csv',
    'tsv',
    'xlsx',
    'xls',
    'docx',
    'doc',
    'pptx',
    'ppt',
    'pdf',
    'png',
    'jpg',
    'jpeg',
    'webp',
    'py',
    'ts',
  ],
  source_extensions: ['py', 'ts'],
};

describe('attachmentRules engine (pure TS)', () => {
  it('extracts last extension case-insensitively, classifies categories, and middle-truncates preserving suffix', () => {
    expect(extractFileExtension('Lecture.03.FINAL.PDF')).toBe('pdf');
    expect(extractFileExtension('archive.tar.gz')).toBe('gz');
    expect(extractFileExtension('.gitignore')).toBe('');
    expect(extractFileExtension('README')).toBe('');

    expect(classifyAttachmentCategory('py', ['py', 'ts'])).toBe('code');
    expect(classifyAttachmentCategory('docx')).toBe('doc');
    expect(classifyAttachmentCategory('xlsx')).toBe('sheet');
    expect(classifyAttachmentCategory('pptx')).toBe('slide');
    expect(classifyAttachmentCategory('webp')).toBe('image');

    const truncated = truncateFilenameMiddle('2026-分布式系统一致性算法详解最终修订版讲义.pptx', 22);
    expect(truncated.endsWith('.pptx')).toBe(true);
    expect(truncated).toContain('…');
    expect(formatFileSize(104_857_600)).toBe('100 MB');
    expect(generateClipboardImageName('image/png', new Date(2026, 11, 14, 9, 5, 3))).toBe(
      'screenshot-20261214-090503.png',
    );
  });

  it('validates 10 files x 100 MiB without total-size limit, and rejects 11th, >100 MiB, empty, and unsupported types (FE-FP-06)', () => {
    const tenMaxFiles = Array.from({ length: 10 }, (_, idx) => ({
      name: `paper-${idx + 1}.pdf`,
      size: DEFAULT_MAX_FILE_BYTES, // 恰好 100 MiB
    }));
    const okBatch = validateCandidateFiles(tenMaxFiles, 0, FULL_CAP);
    expect(okBatch.accepted).toHaveLength(10);
    expect(okBatch.rejected).toHaveLength(0);

    // 混合批次：第 11 份、100 MiB + 1B、0 字节、.zip
    const mixed = validateCandidateFiles(
      [
        { name: 'ok.txt', size: 128 },
        { name: 'too-big.pdf', size: DEFAULT_MAX_FILE_BYTES + 1 },
        { name: 'empty.md', size: 0 },
        { name: 'archive.zip', size: 1024 },
        { name: 'overflow.py', size: 256 },
      ],
      9,
      FULL_CAP,
    );
    expect(mixed.accepted.map((f) => f.name)).toEqual(['ok.txt']);
    expect(mixed.rejected.map((r) => [r.name, r.code])).toEqual([
      ['too-big.pdf', 'FILE_TOO_LARGE'],
      ['empty.md', 'EMPTY_FILE'],
      ['archive.zip', 'UNSUPPORTED_FILE_TYPE'],
      ['overflow.py', 'TOO_MANY_FILES'],
    ]);
  });

  it('enforces send gate rules for empty question, pending/failed/missing uploads, stale and historical states', () => {
    expect(
      evaluateSendGate({
        question: '   ',
        uploads: [{ state: 'ready', availability: 'available' }],
      }),
    ).toMatchObject({ allowed: false, reasonCode: 'EMPTY_QUESTION', message: null });

    expect(
      evaluateSendGate({
        question: '解释这份资料',
        uploads: [{ state: 'confirming', availability: 'available' }],
      }),
    ).toMatchObject({ allowed: false, reasonCode: 'UPLOADS_PENDING', message: null });

    expect(
      evaluateSendGate({
        question: '解释这份资料',
        uploads: [{ state: 'failed' }],
      }),
    ).toMatchObject({ allowed: false, reasonCode: 'UPLOADS_FAILED' });

    expect(
      evaluateSendGate({
        question: '解释这份资料',
        uploads: [{ state: 'ready', availability: 'available' }],
        hasMissingFocus: true,
      }),
    ).toMatchObject({ allowed: false, reasonCode: 'MISSING_ATTACHMENT' });

    expect(
      evaluateSendGate({
        question: '解释这份资料',
        uploads: [{ state: 'ready', availability: 'available' }],
      }),
    ).toMatchObject({ allowed: true, reasonCode: null });
  });

  it('strictly parses #ct-file/{uuid} citations and rejects malformed or unauthorized query params', () => {
    const id = '550e8400-e29b-41d4-a716-446655440001';
    expect(parseAttachmentCitationHref(`#ct-file/${id}`)).toEqual({ attachmentId: id });
    expect(
      parseAttachmentCitationHref(
        `#ct-file/${id}?page=3&line_start=10&line_end=18&sheet=${encodeURIComponent('财务表 1')}&chapter=${encodeURIComponent('第3章')}`,
      ),
    ).toEqual({
      attachmentId: id,
      page: 3,
      lineStart: 10,
      lineEnd: 18,
      sheet: '财务表 1',
      chapter: '第3章',
    });

    // 非法情况一律返回 null
    expect(parseAttachmentCitationHref('#ct-file/not-a-uuid')).toBeNull();
    expect(parseAttachmentCitationHref(`#ct-file/${id}?unknown=1`)).toBeNull();
    expect(parseAttachmentCitationHref(`#ct-file/${id}?page=1&page=2`)).toBeNull();
    expect(parseAttachmentCitationHref(`#ct-file/${id}?page=0`)).toBeNull();
    expect(parseAttachmentCitationHref(`#ct-file/${id}?line_end=5`)).toBeNull();
    expect(parseAttachmentCitationHref(`#ct-file/${id}?line_start=8&line_end=3`)).toBeNull();
    expect(parseAttachmentCitationHref('https://example.com/#ct-file/550e8400-e29b-41d4-a716-446655440001')).toBeNull();
  });

  it('renders valid #ct-file links safely without breaking normalization_version=1 visible text offsets', () => {
    const id = '550e8400-e29b-41d4-a716-446655440001';
    const md = `参考 [讲义 第3页](#ct-file/${id}?page=3) 与 [非法](#ct-file/bad?x=1) 以及 \`[代码内](#ct-file/${id})\`。`;
    const rendered = renderMarkdownSync(md);

    expect(rendered.html).toContain(`data-ct-file-href="#ct-file/${id}?page=3"`);
    expect(rendered.html).toContain('data-invalid-citation="true"');
    expect(rendered.html).not.toContain('target="_blank"');
    // 代码块/行内代码里的链接不被当作 citation
    const citationMatches = rendered.html.match(/data-ct-file-href=/g) ?? [];
    expect(citationMatches).toHaveLength(1);

    // 规范化 v1 仅计可见链接文字，与 DOM 文本节点保持一致
    const plain = extractPlainTextFromMarkdown(md);
    expect(plain).toContain('参考 讲义 第3页 与 非法');
    expect(plain).not.toContain(id);
  });

  it('applies browser safety limits on preview_kind', () => {
    expect(resolveEffectivePreviewKind('image', 'image/png')).toBe('image');
    expect(resolveEffectivePreviewKind('image', 'image/svg+xml')).toBe('none');
    expect(resolveEffectivePreviewKind('text', 'text/plain')).toBe('text');
    expect(resolveEffectivePreviewKind('pdf', 'application/pdf', { pdfSupported: false })).toBe('none');
    expect(resolveEffectivePreviewKind('none', 'application/msword')).toBe('none');
  });
});
