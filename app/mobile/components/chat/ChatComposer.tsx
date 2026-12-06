import type { RefObject } from 'react';
import { Pressable, StyleSheet, Text, TextInput, View } from 'react-native';
import { ChatIcon } from './ChatHeader';
import { layout } from '../../layout';
export function ChatComposer({ inputRef, value, onChange, onSend, onStop, onFocus, onBlur, onLayout, onContentSizeChange, blocked, pending, conversation, error, assets, live = false }: {
  inputRef: RefObject<TextInput | null>; value: string; onChange: (text: string) => void; onSend: () => void; onStop?: () => void;
  onFocus: () => void; onBlur: () => void; onLayout: () => void; onContentSizeChange: () => void;
  blocked: boolean; pending: boolean; conversation: boolean; error: string; assets: { plus: number; mic: number; send: number }; live?: boolean;
}) {
  return <View onLayout={onLayout} style={styles.composerArea}>
    <View style={styles.composer}>
      <ChatIcon label="Attachments unavailable" asset={assets.plus} size={20} tone="muted" />
      <TextInput ref={inputRef} value={value} onChangeText={onChange} editable={!blocked} multiline
        placeholder={conversation ? 'Ask a follow-up question' : 'Ask GovAI anything'} placeholderTextColor="#666666"
        accessibilityLabel="Message draft" accessibilityHint={live ? 'Send asks GovAI your question. Only the latest message is sent.' : 'Local demo only. Send prepares a mock response. Drafts are cleared when you exit.'}
        onFocus={onFocus} onBlur={onBlur} onContentSizeChange={onContentSizeChange} style={styles.input} />
      <ChatIcon label="Microphone unavailable" asset={assets.mic} size={17} />
      {pending && onStop ? <Pressable onPress={onStop} disabled={blocked} accessibilityRole="button" accessibilityLabel="Stop response" accessibilityState={{ disabled: blocked }} style={styles.stopTarget}>
        <View style={styles.stopDisc}><View style={styles.stopSquare} /></View>
      </Pressable> : <ChatIcon label={live ? 'Send message' : 'Send local message'} asset={assets.send} size={17} tone="brand" onPress={onSend} disabled={blocked || pending || !value.trim()} />}
    </View>
    {!!error && <Text accessibilityRole="alert" accessibilityLiveRegion="polite" style={styles.error}>{error}</Text>}
  </View>;
}
const styles = StyleSheet.create({
  stopTarget: { width: layout.touchTarget, minHeight: layout.touchTarget, alignItems: 'center', justifyContent: 'center', flexShrink: 0 },
  stopDisc: { width: 40, height: 40, borderRadius: 20, backgroundColor: '#a30f2d', alignItems: 'center', justifyContent: 'center' },
  stopSquare: { width: 14, height: 14, borderRadius: 2, backgroundColor: '#fff' },
  composerArea: { paddingHorizontal: 16, paddingTop: 8, paddingBottom: 12 },
  composer: { flexDirection: 'row', alignItems: 'center', padding: 6, gap: 2, borderRadius: 30, borderWidth: 1, borderColor: '#f1f5f9', boxShadow: '0px 4px 14px rgba(23,32,51,0.07)' },
  input: { flex: 1, minWidth: 0, minHeight: layout.touchTarget, fontFamily: 'Inter_400Regular', fontSize: 13, lineHeight: 20, color: '#142033', paddingHorizontal: 2, paddingVertical: 12 },
  error: { fontFamily: 'Inter_400Regular', fontSize: 13, lineHeight: 19, color: '#a30f2d', paddingTop: 4 },
});
