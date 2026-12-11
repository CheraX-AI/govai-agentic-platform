// Tests the version 1 block contract: valid shapes, limits, URLs and per-block dropping.
import { describe, expect, it } from 'vitest';
import { MAX_BLOCKS, readBlock, readBlocks, readReplyBlocks, safeBlockUrl, safeEmail, validReplyBlocks } from './blocks';

// Backend golden fixtures, read raw since some hold lone surrogates; the file name gives the verdict.
const golden = import.meta.glob<string>('../../../backend/pkg/chatcontract/testdata/blocks/*.json', { eager: true, query: '?raw', import: 'default' });

describe('readBlock', () => {
  it('accepts every block type', () => {
    const blocks = [
      { type: 'text', text: 'Hello' },
      { type: 'steps', title: 'Apply', items: [{ title: 'One', text: 'Fill the form' }, { text: 'Submit' }] },
      { type: 'document_checklist', items: [{ text: 'NIC copy', required: true, note: 'Both sides' }, { text: 'Photo', required: false }] },
      { type: 'office_details', name: 'Divisional Secretariat', phone: '+94 11 2 123456', website: 'https://www.ds.gov.lk/', map_url: 'https://www.google.com/maps/place/x' },
      { type: 'download', items: [{ title: 'Form A', url: 'https://www.drp.gov.lk/form.pdf', file_type: 'PDF', size: '120 KB' }] },
      { type: 'fees', items: [{ label: 'Normal', amount: '500', currency: 'LKR' }], processing_time: '2 weeks' },
      { type: 'clarification', question: 'Which service?', options: [{ label: 'New' }, { label: 'Renewal' }] },
      { type: 'notice', level: 'warning', title: 'Note', text: 'Bring originals.' },
      { type: 'follow_up_questions', items: ['How long does it take?'] },
    ];
    expect(blocks.map(readBlock).every(Boolean)).toBe(true);
    expect(readBlock(blocks[5])).toEqual({ type: 'fees', items: [{ label: 'Normal', amount: '500', currency: 'LKR' }], processing_time: '2 weeks' });
  });

  it('rejects broken shapes and limits', () => {
    expect(readBlock({ type: 'text', text: '  ' })).toBeUndefined();
    expect(readBlock({ type: 'text', text: 'x'.repeat(2001) })).toBeUndefined();
    expect(readBlock({ type: 'steps', title: 'x'.repeat(301), items: [{ text: 'a' }] })).toBeUndefined();
    expect(readBlock({ type: 'steps', items: Array.from({ length: 21 }, () => ({ text: 'a' })) })).toBeUndefined();
    expect(readBlock({ type: 'steps', items: [] })).toBeUndefined();
    expect(readBlock({ type: 'document_checklist', items: [{ text: 'a', required: 'yes' }] })).toBeUndefined();
    expect(readBlock({ type: 'clarification', question: 'q', options: [{ label: 'only one' }] })).toBeUndefined();
    expect(readBlock({ type: 'clarification', question: 'q', options: Array.from({ length: 7 }, (_, i) => ({ label: `o${i}` })) })).toBeUndefined();
    expect(readBlock({ type: 'follow_up_questions', items: ['a', 'b', 'c', 'd', 'e'] })).toBeUndefined();
    expect(readBlock({ type: 'notice', level: 'danger', text: 'x' })).toBeUndefined();
    expect(readBlock({ type: 'fees', items: [{ label: 'a', amount: 500, currency: 'LKR' }] })).toBeUndefined();
    expect(readBlock({ type: 'text', text: 'x', html: '<b>x</b>' })).toBeUndefined();
    expect(readBlock({ type: 'text', text: 'Click <a href=x>here</a>' })).toBeUndefined();
    expect(readBlock({ type: 'text', text: 'a < b and 2<3' })).toEqual({ type: 'text', text: 'a < b and 2<3' });
    expect(readBlock({ type: 'clarification', question: 'q', options: [{ label: 'A\nB' }, { label: 'C' }] })).toBeUndefined();
    expect(readBlock({ type: 'video', url: 'https://x.gov.lk' })).toBeUndefined();
    expect(readBlock('text')).toBeUndefined();
    expect(readBlock({ type: 'toString' })).toBeUndefined();
  });

  it('drops blocks with unsafe links', () => {
    for (const url of ['javascript:alert(1)', 'http://www.gov.lk/a', 'https://evil.example/a', 'https://user:pw@www.gov.lk/', 'https://gov.lk.evil.com/', 'https://notgov.lk/', 'https://www.gov.lk:443/', 'https:www.gov.lk/']) {
      expect(readBlock({ type: 'download', items: [{ title: 'Form', url }] })).toBeUndefined();
      expect(readBlock({ type: 'office_details', name: 'Office', website: url })).toBeUndefined();
    }
  });
});

describe('office email', () => {
  const office = (email: string) => readBlock({ type: 'office_details', name: 'Office', email });
  it('accepts plain addresses only', () => {
    expect(office('info@immigration.gov.lk')).toBeDefined();
    expect(office('first.last+desk@ds-office.gov.lk')).toBeDefined();
    for (const email of ['x@gov.lk?cc=a@evil.test&body=hi', 'x%40y@gov.lk', 'x@gov', 'x@-gov.lk', 'x@gov-.lk', 'x@gov..lk', 'a b@gov.lk', 'x@' + 'a'.repeat(64) + '.lk', 'x'.repeat(250) + '@g.lk']) {
      expect(office(email)).toBeUndefined();
      expect(safeEmail(email)).toBeUndefined();
    }
  });
});

describe('safeBlockUrl', () => {
  it('allows gov.lk and, for maps, Google Maps', () => {
    expect(safeBlockUrl('https://gov.lk/')).toBe('https://gov.lk/');
    expect(safeBlockUrl('https://www.immigration.gov.lk/a?b=1')).toBe('https://www.immigration.gov.lk/a?b=1');
    expect(safeBlockUrl('https://maps.google.com/?q=x')).toBeUndefined();
    expect(safeBlockUrl('https://maps.google.com/?q=x', true)).toBe('https://maps.google.com/?q=x');
    expect(safeBlockUrl('https://www.google.com/search?q=x', true)).toBeUndefined();
    expect(safeBlockUrl('https://www.gov.lk/a b')).toBeUndefined();
  });

  it('checks host labels', () => {
    expect(safeBlockUrl('https://e-services.gov.lk/')).toBe('https://e-services.gov.lk/');
    expect(safeBlockUrl('https://' + 'a'.repeat(63) + '.gov.lk/')).toBeDefined();
    for (const host of ['-x.gov.lk', 'x-.gov.lk', 'a'.repeat(64) + '.gov.lk', 'x..gov.lk', 'x.gov.lk.']) expect(safeBlockUrl('https://' + host + '/')).toBeUndefined();
  });

  it('rejects dot segments in the path, also percent-encoded', () => {
    expect(safeBlockUrl('https://www.gov.lk/a/.well/b...c')).toBeDefined();
    expect(safeBlockUrl('https://www.gov.lk/a?x=/../')).toBeDefined();
    for (const path of ['/./a', '/a/../b', '/a/.', '/a/..', '/a/%2e%2E/b', '/a/.%2e', '/%2E/a']) expect(safeBlockUrl('https://www.gov.lk' + path)).toBeUndefined();
  });
});

describe('readBlocks', () => {
  it('keeps valid blocks, drops invalid and unknown ones, caps the count', () => {
    expect(readBlocks([{ type: 'text', text: 'ok' }, { type: 'nope' }, { type: 'text' }, null])).toEqual([{ type: 'text', text: 'ok' }]);
    expect(readBlocks(Array.from({ length: MAX_BLOCKS }, () => ({ type: 'text', text: 'a' })))).toHaveLength(MAX_BLOCKS);
    expect(readBlocks(Array.from({ length: MAX_BLOCKS + 1 }, () => ({ type: 'text', text: 'a' })))).toEqual([]);
    expect(readBlocks('blocks')).toEqual([]);
  });

  it('reads reply blocks only for version 1', () => {
    const blocks = [{ type: 'text', text: 'ok' }];
    expect(readReplyBlocks({ answer: 'a', blocks_version: 1, blocks })).toHaveLength(1);
    expect(readReplyBlocks({ answer: 'a', blocks_version: 2, blocks })).toEqual([]);
    expect(readReplyBlocks({ answer: 'a', blocks })).toEqual([]);
  });

  it('counts code points and treats space like the backend', () => {
    expect(readBlock({ type: 'follow_up_questions', items: ['😀'.repeat(300)] })).toBeDefined();
    expect(readBlock({ type: 'follow_up_questions', items: ['😀'.repeat(301)] })).toBeUndefined();
    expect(readBlock({ type: 'text', text: '\u3000\u00a0' })).toBeUndefined();
    for (const blank of ['\ufeff', '\u200b \u200c', '\u200d\u2060']) expect(readBlock({ type: 'text', text: blank })).toBeUndefined();
    expect(readBlock({ type: 'text', text: 'ශ්\u200dරී ලංකාව' })).toBeDefined();
    expect(readBlock({ type: 'text', text: 'க்\u200cஷ' })).toBeDefined();
    expect(readBlock({ type: 'text', text: 'a\ud800' })).toBeUndefined();
  });

  it('keeps Sinhala and Tamil text', () => {
    expect(readBlocks([{ type: 'text', text: 'ජාතික හැඳුනුම්පත' }, { type: 'text', text: 'தேசிய அடையாள அட்டை' }])).toHaveLength(2);
  });
});

describe('backend golden fixtures', () => {
  const files = Object.entries(golden);
  it('are present', () => expect(files.length).toBeGreaterThan(20));
  it.each(files)('%s', (path, raw) => {
    const fixture = JSON.parse(raw) as { valid: boolean; reply: unknown };
    const name = path.split('/').pop() ?? '';
    expect(fixture.valid).toBe(name.startsWith('valid_'));
    expect(validReplyBlocks(fixture.reply)).toBe(fixture.valid);
  });
});
