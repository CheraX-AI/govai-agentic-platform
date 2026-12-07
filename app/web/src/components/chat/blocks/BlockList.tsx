// Renders an answer's structured blocks in order.
import type { Block } from '../../../chat/types'
import { BlockView } from './registry'
import type { BlockActions } from './registry'
import '../../../styles/blocks.css'

export function BlockList({ blocks, ...actions }: { blocks: Block[] } & BlockActions) {
  return <div className="block-list">{blocks.map((block, index) => <BlockView key={index} block={block} {...actions} />)}</div>
}
