import { useState } from 'react';
import type { ReactNode } from 'react';
import { Modal, Pressable, ScrollView, StyleSheet, Text, View } from 'react-native';
import type { ChatSource } from '../services/chatApi';
import { parseSafeMarkdown, readableMarkdownLinks, responseCopyText } from '../services/messageTemplates';
import { layout } from '../layout';
import { SourceEvidence } from './SourceEvidence';

function Label({ value, strong = false }: { value: string; strong?: boolean }) {
  return <Text selectable style={[s.body, strong && s.strong]}>{value}</Text>;
}
export function MessageTemplateRenderer({ answer, sources = [], children }: { answer: string; sources?: ChatSource[]; children?: ReactNode }) {
  const [sourceNumber, setSourceNumber] = useState<number | null>(null);
  const [copyOpen, setCopyOpen] = useState(false);
  function markers(value: string, strong: boolean, prefix: number) {
    const parts = value.split(/(\[\d{1,3}\])/g);
    if (parts.length > 300) return [<Label key={prefix} value={value} strong={strong} />];
    return parts.map((part, i) => {
      const marker = /^\[([1-9]\d{0,2})\]$/.exec(part);
      const match = marker ? sources.find(item => item.number === Number(marker[1])) : undefined;
      return match ? <Pressable key={`${prefix}-${i}`} accessibilityRole="button" accessibilityLabel={`Open source ${match.number}: ${match.title}`} onPress={() => setSourceNumber(match.number)} style={s.reference}><Text style={s.referenceText}>{part}</Text></Pressable> : <Text key={`${prefix}-${i}`} selectable accessibilityLabel={/^\[\d{1,3}\]$/.test(part) ? `Source ${part.slice(1, -1)} unavailable` : undefined} style={[s.body, strong && s.strong, /^\[\d{1,3}\]$/.test(part) && s.missingReference]}>{part}</Text>;
    });
  }
  function inline(value: string) {
    // Links remain readable but inactive until GA-289's destination policy is agreed.
    const readable = readableMarkdownLinks(value);
    const parts = readable.split(/(\*\*[^*\n]+\*\*)/g);
    if (parts.length > 300) return <Label value={readable} />;
    return <View style={s.inlineRow}>{parts.flatMap((part, i) => {
      const strong = part.startsWith('**') && part.endsWith('**');
      return markers(strong ? part.slice(2, -2) : part, strong, i);
    })}</View>;
  }
  function table(columns: string[], rows: string[][]) {
    return <View style={s.tableWrap}><Text style={s.caption}>Swipe horizontally to read all columns.</Text><ScrollView horizontal accessibilityLabel="Guidance table. Scroll horizontally for additional columns." nestedScrollEnabled><View>{[columns, ...rows].map((row, i) => <View key={i} style={[s.tableRow, i === 0 && s.tableHead]}>{row.map((cell, j) => <View key={j} style={s.cell}><Text accessibilityRole={i === 0 ? 'header' : undefined} selectable style={[s.body, i === 0 && s.strong]}>{i === 0 ? cell : `${columns[j]}: ${cell}`}</Text></View>)}</View>)}</View></ScrollView></View>;
  }
  function markdown(value: string) {
    return parseSafeMarkdown(value).map((part, i) => part.kind === 'table' ? <View key={i}>{table(part.columns, part.rows)}</View> : <View key={i} style={s.markdownLine}>{part.kind === 'heading' ? <Text accessibilityRole="header" style={[s.heading]}>{part.text}</Text> : inline(part.text)}</View>);
  }
  const copyText = responseCopyText(answer, sources);
  return <View style={s.root}>
    <View style={s.bubble}>{markdown(answer)}{children}
      {sources.length > 0 && <View style={s.sourceList}><Text style={s.caption}>Source references</Text>{sources.map(source => <Pressable key={source.number} accessibilityRole="button" accessibilityLabel={`Open source ${source.number}: ${source.title}${source.page ? `, page ${source.page}` : ''}`} style={s.sourceButton} onPress={() => setSourceNumber(source.number)}><Text style={[s.caption]}>[{source.number}] {source.title}{source.page ? ` · p. ${source.page}` : ''}</Text></Pressable>)}</View>}
      {!sources.length && <Text style={s.caption}>No source information was returned with this answer.</Text>}
    </View>
    <Pressable accessibilityRole="button" accessibilityLabel="Select response text to copy" style={s.copy} onPress={() => setCopyOpen(true)}><Text style={s.referenceText}>Select to copy</Text></Pressable>
    <Modal visible={sourceNumber !== null || copyOpen} transparent animationType="none" onRequestClose={() => { setSourceNumber(null); setCopyOpen(false); }}>
      <View style={s.scrim}><View style={s.sheet} accessibilityViewIsModal><Text accessibilityRole="header" style={s.heading}>{copyOpen ? 'Copy response' : `Source ${sourceNumber ?? ''}`}</Text>
        <ScrollView style={s.modalScroll} contentContainerStyle={s.modalContent}>{copyOpen ? <><Text style={s.caption}>Long-press the text and choose Select all, then Copy.</Text><Label value={copyText} /></> : sourceNumber !== null && <SourceEvidence number={sourceNumber} sources={sources} onSelect={setSourceNumber} />}</ScrollView>
        <Pressable accessibilityRole="button" accessibilityLabel="Close source or copy panel" onPress={() => { setSourceNumber(null); setCopyOpen(false); }} style={s.close}><Text style={s.referenceText}>Close</Text></Pressable>
      </View></View>
    </Modal>
  </View>;
}
const s = StyleSheet.create({
  root: { gap: 6 }, bubble: { backgroundColor: '#f5f5f5', borderWidth: 1, borderColor: '#ececec', borderRadius: 20, borderTopLeftRadius: 6, padding: 14, gap: 12 },
  body: { fontFamily: 'Inter_400Regular', color: '#142033', fontSize: 15, lineHeight: 24 }, strong: { fontFamily: 'Inter_600SemiBold' }, heading: { fontFamily: 'Inter_600SemiBold', color: '#142033', fontSize: 16, lineHeight: 25 },
  caption: { fontFamily: 'Inter_400Regular', color: '#666', fontSize: 12, lineHeight: 19 }, markdownLine: { marginBottom: 3 },
  tableWrap: { gap: 7 }, tableRow: { flexDirection: 'row' }, tableHead: { backgroundColor: '#f8fafc' }, cell: { width: 160, padding: 10, borderWidth: .5, borderColor: '#d9dee5' },
  reference: { minWidth: layout.touchTarget, minHeight: layout.touchTarget, justifyContent: 'center', alignItems: 'center' }, referenceText: { color: '#891b30', fontFamily: 'Inter_500Medium', fontSize: 13, lineHeight: 20 },
  missingReference: { color: '#666', textDecorationLine: 'underline', textDecorationStyle: 'dotted' },
  inlineRow: { flexDirection: 'row', flexWrap: 'wrap', alignItems: 'center' },
  sourceList: { gap: 3 }, sourceButton: { minHeight: layout.touchTarget, justifyContent: 'center', paddingVertical: 5 }, copy: { minHeight: layout.touchTarget, alignSelf: 'flex-start', justifyContent: 'center', paddingHorizontal: 6 },
  scrim: { flex: 1, backgroundColor: '#0006', justifyContent: 'center', padding: 24 }, sheet: { backgroundColor: '#fff', borderRadius: 18, padding: 20, gap: 12, maxHeight: '85%', width: '100%', maxWidth: 640, alignSelf: 'center' }, modalScroll: { flexShrink: 1 }, modalContent: { gap: 14, paddingBottom: 12 }, close: { minHeight: layout.touchTarget, justifyContent: 'center', alignItems: 'center', borderWidth: 1, borderColor: '#e5e7eb', borderRadius: 12 },
});
