import { useState } from 'react';
import { Image, Pressable, ScrollView, Text, View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import { chatTemplates, templateExamples } from '../components/chatTemplates/registry';
import { conversationAssets } from '../chatDemo';
import { s } from '../components/chatTemplates/shared/previewStyles';

const examples = templateExamples;
export default function MessageTemplatesPreviewScreen({ onExit }: { onExit: () => void }) {
  const [selectedIndex, setIndex] = useState(0);
  const index = Math.min(selectedIndex, examples.length - 1);
  if (!__DEV__ || process.env.EXPO_PUBLIC_MESSAGE_TEMPLATES_PREVIEW !== '1') return null;
  const example = examples[index];
  const Template = chatTemplates[index].component;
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
        <Template value={example} />
        {example.followUps && <View style={s.followUps}><Text style={s.cardTitle}>Ask next</Text>{example.followUps.map(value => <Pressable key={value} disabled accessibilityRole="button" accessibilityState={{ disabled: true }} accessibilityLabel={`${value}. Unavailable in the gallery.`} style={s.choice}><Text style={s.body}>{value}</Text></Pressable>)}</View>}
      </ScrollView>
      <View style={s.composer}><Text style={s.caption}>Message input unavailable in the gallery</Text></View>
      <View style={s.footer}><Pressable disabled={index === 0} accessibilityRole="button" accessibilityState={{ disabled: index === 0 }} accessibilityLabel="Previous template" style={s.icon} onPress={() => select(index - 1)}><Text style={s.accent}>Previous</Text></Pressable><Text style={s.caption}>Preview · No AI calls</Text><Pressable disabled={index === examples.length - 1} accessibilityRole="button" accessibilityState={{ disabled: index === examples.length - 1 }} accessibilityLabel="Next template" style={s.icon} onPress={() => select(index + 1)}><Text style={s.accent}>Next</Text></Pressable></View>
    </View>
  </SafeAreaView>;
}
