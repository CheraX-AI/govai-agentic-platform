// Fees as a small table, with the processing time below it.
import { useId } from 'react'
import { strings } from '../../../chat/strings'
import type { FeesBlock as Fees } from '../../../chat/types'

export function FeesBlock({ block }: { block: Fees }) {
  const heading = useId()
  return (
    <section className="block block-fees" aria-labelledby={heading}>
      <h3 id={heading}>{block.title ?? strings.fees}</h3>
      <table>
        <thead><tr><th scope="col">{strings.feeItem}</th><th scope="col">{strings.feeAmount}</th></tr></thead>
        <tbody>
          {block.items.map((fee, index) => (
            <tr key={index}>
              <th scope="row">{fee.label}{fee.note && <small className="block-muted">{fee.note}</small>}</th>
              <td>{fee.currency} {fee.amount}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {block.processing_time && <p><strong>{strings.processingTime}:</strong> {block.processing_time}</p>}
    </section>
  )
}
