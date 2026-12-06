import { useState } from 'react';
import type { ReactNode } from 'react';
import { ActivityIndicator, Pressable, Text, View } from 'react-native';
import { MessageTemplateRenderer } from '../../chat/MessageTemplateRenderer';
import type { PreviewCard, TemplateExample } from './types';
import { s } from './previewStyles';

export function ActionPreview({ card }: { card: PreviewCard }) {
  return <View style={s.card}><Text accessibilityRole="header" style={s.cardTitle}>{card.title}</Text>
    {card.map && <View style={s.map}><Text style={s.caption}>Map preview unavailable</Text><Text style={s.caption}>No provider connected · No verified pin</Text></View>}
    <Text selectable style={s.body}>{card.detail}</Text>
    <View style={s.actions}>{card.actions?.map(label => <Pressable key={label} disabled accessibilityRole="button" accessibilityLabel={`${label}. Disconnected preview only.`} accessibilityState={{ disabled: true }} style={s.disabled}><Text style={s.disabledText}>{label}</Text></Pressable>)}</View>
    {card.actions && <Text style={s.caption}>Preview only · GA-289 integration unavailable</Text>}
  </View>;
}

export function StatePreview() {
  const [state, setState] = useState('loading');
  return <View style={s.card}><View style={s.actions}>{['loading', 'empty', 'error', 'success'].map(value => <Pressable key={value} accessibilityRole="button" accessibilityState={{ selected: state === value }} style={[s.choice, state === value && s.selected]} onPress={() => setState(value)}><Text style={s.caption}>{value}</Text></Pressable>)}</View>
    {state === 'loading' ? <View accessibilityLiveRegion="polite" style={s.actions}><ActivityIndicator color="#a30f2d" /><Text style={s.body}>GovAI is preparing a response…</Text></View> : <Text accessibilityLiveRegion="polite" style={s.body}>{state === 'empty' ? 'No answer was returned.' : state === 'error' ? 'The response could not be confirmed. You can retry.' : 'Local retry example completed. No request was sent.'}</Text>}
    {state === 'error' && <Pressable accessibilityRole="button" accessibilityLabel="Retry local example. No network request." style={s.choice} onPress={() => setState('success')}><Text style={s.accent}>Retry example</Text></Pressable>}
  </View>;
}

export function TemplateContent({ example, children }: { example: TemplateExample; children?: ReactNode }) {
  return <MessageTemplateRenderer answer={example.answer} presentation={example.presentation} sources={example.id === 'T01' ? [{ number: 1, title: 'Synthetic design fixture — not an official document' }, { number: 2, title: 'Second synthetic design fixture — not an official document', page: 3 }] : []}>{children}</MessageTemplateRenderer>;
}
