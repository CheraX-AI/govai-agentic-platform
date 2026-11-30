import { useState } from 'react';
import { ActivityIndicator, Image, Pressable, ScrollView, StyleSheet, Text, View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import { MessageTemplateRenderer } from '../components/MessageTemplateRenderer';
import { templateExamples } from '../services/templatePreviewData';
import type { PreviewCard } from '../services/templatePreviewData';
import { conversationAssets } from '../chatDemo';
import { layout } from '../layout';

function ActionPreview({ card }: { card: PreviewCard }) {
  return <View style={s.card}><Text accessibilityRole="header" style={s.cardTitle}>{card.title}</Text>
    {card.map && <View style={s.map}><Text style={s.caption}>Map preview unavailable</Text><Text style={s.caption}>No provider connected · No verified pin</Text></View>}
    <Text selectable style={s.body}>{card.detail}</Text>
    <View style={s.actions}>{card.actions?.map(label => <Pressable key={label} disabled accessibilityRole="button" accessibilityLabel={`${label}. Disconnected preview only.`} accessibilityState={{ disabled: true }} style={s.disabled}><Text style={s.disabledText}>{label}</Text></Pressable>)}</View>
    {card.actions && <Text style={s.caption}>Preview only · GA-289 integration unavailable</Text>}
  </View>;
}
function StatePreview() {
  const [state, setState] = useState('loading');
  return <View style={s.card}><View style={s.actions}>{['loading', 'empty', 'error', 'success'].map(value => <Pressable key={value} accessibilityRole="button" accessibilityState={{ selected: state === value }} style={[s.choice, state === value && s.selected]} onPress={() => setState(value)}><Text style={s.caption}>{value}</Text></Pressable>)}</View>
    {state === 'loading' ? <View accessibilityLiveRegion="polite" style={s.actions}><ActivityIndicator color="#a30f2d" /><Text style={s.body}>GovAI is preparing a response…</Text></View> : <Text accessibilityLiveRegion="polite" style={s.body}>{state === 'empty' ? 'No answer was returned.' : state === 'error' ? 'The response could not be confirmed. You can retry.' : 'Local retry example completed. No request was sent.'}</Text>}
    {state === 'error' && <Pressable accessibilityRole="button" accessibilityLabel="Retry local example. No network request." style={s.choice} onPress={() => setState('success')}><Text style={s.accent}>Retry example</Text></Pressable>}
  </View>;
}
const examples = templateExamples;
export default function MessageTemplatesPreviewScreen({ onExit }: { onExit: () => void }) {
  const [selectedIndex, setIndex] = useState(0);
  const index = Math.min(selectedIndex, examples.length - 1);
  if (!__DEV__ || process.env.EXPO_PUBLIC_MESSAGE_TEMPLATES_PREVIEW !== '1') return null;
  const example = examples[index];
  function select(next: number) { setIndex(next); }
  return <SafeAreaView style={s.root} edges={['top', 'left', 'right', 'bottom']}>
    <View style={s.frame}>
      <View style={s.header}><Pressable accessibilityRole="button" accessibilityLabel="Exit template gallery" onPress={onExit} style={s.icon}><Text style={s.accent}>Back</Text></Pressable><View style={s.title}><Text accessibilityRole="header" style={s.cardTitle}>{example.id} · {example.title}</Text><Text style={s.caption}>Mobile template gallery</Text></View><Text style={s.caption}>{index + 1}/{examples.length}</Text></View>
      <ScrollView horizontal style={s.selector} contentContainerStyle={s.selectorContent} accessibilityLabel="Choose a template">
        {examples.map((item, i) => <Pressable key={item.id} accessibilityRole="button" accessibilityLabel={`${item.id}: ${item.title}`} accessibilityState={{ selected: i === index }} style={[s.choice, i === index && s.selected]} onPress={() => select(i)}><Text style={s.accent}>{item.id}</Text></Pressable>)}
      </ScrollView>
      <ScrollView key={example.id} style={s.messages} contentContainerStyle={s.content} keyboardShouldPersistTaps="handled">
        <Text style={s.caption}>Local visual fixtures · No government guidance verified</Text>
        <View style={s.question}><Text style={s.questionText}>{example.question}</Text></View>
        <View style={s.sender}><Image source={conversationAssets.avatar} style={s.avatar} accessible={false} /><Text style={s.cardTitle}>GovAI</Text><Text style={s.caption}>Sample response</Text></View>
        <MessageTemplateRenderer answer={example.answer} presentation={example.presentation} sources={example.id === 'T01' ? [{ number: 1, title: 'Synthetic design fixture — not an official document' }, { number: 2, title: 'Second synthetic design fixture — not an official document', page: 3 }] : []}>
          {example.cards?.map((card, i) => <ActionPreview key={i} card={card} />)}
          {example.id === 'T08' && <StatePreview />}
        </MessageTemplateRenderer>
        {example.followUps && <View style={s.followUps}><Text style={s.cardTitle}>Ask next</Text>{example.followUps.map(value => <Pressable key={value} disabled accessibilityRole="button" accessibilityState={{ disabled: true }} accessibilityLabel={`${value}. Unavailable in the gallery.`} style={s.choice}><Text style={s.body}>{value}</Text></Pressable>)}</View>}
      </ScrollView>
      <View style={s.composer}><Text style={s.caption}>Message input unavailable in the gallery</Text></View>
      <View style={s.footer}><Pressable disabled={index === 0} accessibilityRole="button" accessibilityState={{ disabled: index === 0 }} accessibilityLabel="Previous template" style={s.icon} onPress={() => select(index - 1)}><Text style={s.accent}>Previous</Text></Pressable><Text style={s.caption}>Preview · No AI calls</Text><Pressable disabled={index === examples.length - 1} accessibilityRole="button" accessibilityState={{ disabled: index === examples.length - 1 }} accessibilityLabel="Next template" style={s.icon} onPress={() => select(index + 1)}><Text style={s.accent}>Next</Text></Pressable></View>
    </View>
  </SafeAreaView>;
}
const s = StyleSheet.create({
  root: { flex: 1, backgroundColor: '#fff' }, frame: { flex: 1, width: '100%', maxWidth: 720, alignSelf: 'center' }, header: { flexDirection: 'row', alignItems: 'center', gap: 8, paddingHorizontal: 12, paddingVertical: 6 }, title: { flex: 1, minWidth: 0, alignItems: 'center' },
  body: { fontFamily: 'Inter_400Regular', fontSize: 15, lineHeight: 23, color: '#142033' }, cardTitle: { fontFamily: 'Inter_600SemiBold', fontSize: 15, lineHeight: 23, color: '#142033' }, caption: { fontFamily: 'Inter_400Regular', fontSize: 12, lineHeight: 19, color: '#666' }, accent: { fontFamily: 'Inter_500Medium', color: '#891b30', fontSize: 13, lineHeight: 20 },
  selector: { flexGrow: 0, flexShrink: 0 }, selectorContent: { gap: 8, paddingHorizontal: 16, paddingVertical: 6 }, choice: { minHeight: layout.touchTarget, paddingHorizontal: 12, paddingVertical: 10, borderWidth: 1, borderColor: '#e5e7eb', borderRadius: 16, justifyContent: 'center' }, selected: { backgroundColor: '#fcf3f5', borderColor: '#a30f2d' },
  messages: { flex: 1, minHeight: 0 }, content: { padding: 20, gap: 16 }, question: { alignSelf: 'flex-end', maxWidth: '100%', borderRadius: 20, borderBottomRightRadius: 6, backgroundColor: '#a30f2d', padding: 14 }, questionText: { fontFamily: 'Inter_400Regular', color: '#fff', fontSize: 15, lineHeight: 23 }, sender: { flexDirection: 'row', alignItems: 'center', flexWrap: 'wrap', gap: 8 }, avatar: { width: 30, height: 30, borderRadius: 15 },
  card: { backgroundColor: '#fff', borderWidth: 1, borderColor: '#e5e7eb', borderRadius: 16, padding: 14, gap: 10 }, actions: { flexDirection: 'row', flexWrap: 'wrap', gap: 8 }, disabled: { minHeight: layout.touchTarget, justifyContent: 'center', padding: 12, borderRadius: 12, borderWidth: 1, borderColor: '#e5e7eb', backgroundColor: '#f8fafc' }, disabledText: { fontFamily: 'Inter_500Medium', color: '#757b84', fontSize: 14 }, map: { minHeight: 112, borderRadius: 12, padding: 16, backgroundColor: '#f8fafc', justifyContent: 'center', gap: 8 },
  followUps: { gap: 8, alignItems: 'flex-start' }, composer: { padding: 16, borderTopWidth: 1, borderColor: '#e5e7eb' }, footer: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', gap: 6, paddingHorizontal: 12 }, icon: { minWidth: layout.touchTarget, minHeight: layout.touchTarget, padding: 8, justifyContent: 'center' },
});

