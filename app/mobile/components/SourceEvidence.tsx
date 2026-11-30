import { Pressable, StyleSheet, Text, View } from 'react-native';
import type { ChatSource } from '../services/chatApi';
import { languageFont } from '../services/messageTemplates';
import { layout } from '../layout';

// Display only fields supplied by the existing source contract. URLs are text,
// not validated official actions. Document bytes and excerpts are unavailable.
export function SourceEvidence({ number, sources, onSelect }: { number: number; sources: ChatSource[]; onSelect: (number: number) => void }) {
  const source = sources.find(item => item.number === number);
  return <View style={s.root}>
    {sources.length > 1 && <View style={s.choices} accessibilityLabel="Sources for this answer">{sources.map(item => <Pressable key={item.number} accessibilityRole="button" accessibilityState={{ selected: item.number === number }} accessibilityLabel={`Show source ${item.number}: ${item.title}`} onPress={() => onSelect(item.number)} style={[s.choice, item.number === number && s.selected]}><Text style={s.accent}>[{item.number}]</Text></Pressable>)}</View>}
    {source ? <>
      <Text selectable accessibilityRole="header" style={[s.title, { fontFamily: languageFont(source.title) }]}>{source.title}</Text>
      <Text style={s.label}>Document page</Text><Text selectable style={s.body}>{source.page ? `Page ${source.page}` : 'Page information is unavailable.'}</Text>
      <View style={s.preview}><Text style={s.label}>Document preview unavailable</Text><Text style={s.body}>The document file, excerpt, section and date were not supplied with this answer.</Text></View>
      {source.url && <><Text style={s.label}>Source address</Text><Text selectable style={s.body}>{source.url}</Text><Text style={s.body}>This address is shown as text because it has not been approved for opening.</Text></>}
    </> : <Text accessibilityLiveRegion="polite" style={s.body}>Source information is unavailable.</Text>}
  </View>;
}
const s = StyleSheet.create({
  root: { gap: 10 }, title: { color: '#142033', fontSize: 16, lineHeight: 25 },
  body: { color: '#555', fontFamily: 'Inter_400Regular', fontSize: 14, lineHeight: 23 },
  label: { color: '#142033', fontFamily: 'Inter_600SemiBold', fontSize: 13, lineHeight: 21 },
  choices: { flexDirection: 'row', flexWrap: 'wrap', gap: 8 },
  choice: { minWidth: layout.touchTarget, minHeight: layout.touchTarget, padding: 10, alignItems: 'center', justifyContent: 'center', borderWidth: 1, borderColor: '#e5e7eb', borderRadius: 12 },
  selected: { backgroundColor: '#fcf3f5', borderColor: '#a30f2d' },
  accent: { color: '#891b30', fontFamily: 'Inter_500Medium', fontSize: 13, lineHeight: 20 },
  preview: { backgroundColor: '#f8fafc', padding: 12, borderRadius: 12, gap: 8 },
});
