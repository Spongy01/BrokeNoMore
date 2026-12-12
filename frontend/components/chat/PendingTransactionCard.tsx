import { Button } from '@/components/ui/button'
import type { PendingTransaction } from '@/lib/types'

interface Props {
  transactions: PendingTransaction[]
  busy: boolean
  onConfirm: () => void
  onCancel: () => void
}

function formatCurrency(amount: string) {
  return new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD' }).format(Number(amount))
}

// Parse YYYY-MM-DD as a local date (new Date('2026-01-05') would be UTC and can show the day before)
function formatDate(dateStr: string) {
  const [y, m, d] = dateStr.split('-').map(Number)
  return new Date(y, m - 1, d).toLocaleDateString('en-US', {
    month: 'short',
    day: 'numeric',
    year: 'numeric',
  })
}

export function PendingTransactionCard({ transactions, busy, onConfirm, onCancel }: Props) {
  return (
    <div className="max-w-[75%] rounded-2xl rounded-tl-sm border border-indigo-200 bg-white px-4 py-3 text-sm">
      <p className="font-semibold text-indigo-900">
        {transactions.length === 1 ? 'Add this transaction?' : `Add these ${transactions.length} transactions?`}
      </p>

      <div className="mt-2 space-y-2">
        {transactions.map((t, i) => (
          <dl
            key={i}
            className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-0.5 rounded-lg bg-indigo-50 px-3 py-2 text-xs"
          >
            <dt className="text-gray-500">Date</dt>
            <dd className="text-gray-800">{formatDate(t.date)}</dd>
            <dt className="text-gray-500">Amount</dt>
            <dd
              className={
                t.transaction_type === 'credit'
                  ? 'font-semibold text-green-600'
                  : 'font-semibold text-red-500'
              }
            >
              {t.transaction_type === 'credit' ? '+' : '-'}
              {formatCurrency(t.amount)}
            </dd>
            <dt className="text-gray-500">Type</dt>
            <dd className="capitalize text-gray-800">{t.transaction_type}</dd>
            <dt className="text-gray-500">Category</dt>
            <dd className="text-gray-800">{t.category}</dd>
            <dt className="text-gray-500">Description</dt>
            <dd className="text-gray-800">{t.description}</dd>
            <dt className="text-gray-500">Source</dt>
            <dd className="text-gray-800">{t.source ?? '—'}</dd>
          </dl>
        ))}
      </div>

      <div className="mt-3 flex justify-end gap-2">
        <Button variant="outline" size="sm" onClick={onCancel} disabled={busy}>
          Cancel
        </Button>
        <Button
          size="sm"
          onClick={onConfirm}
          disabled={busy}
          className="bg-indigo-500 text-white hover:bg-indigo-600"
        >
          Confirm
        </Button>
      </div>
    </div>
  )
}
