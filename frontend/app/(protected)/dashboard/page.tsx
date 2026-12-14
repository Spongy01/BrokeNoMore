'use client'

import { Fragment, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { apiGet } from '@/lib/api'
import type { Transaction } from '@/lib/types'
import { Badge } from '@/components/ui/badge'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/ui/table'
import { Button } from '@/components/ui/button'
import { Plus, Upload } from 'lucide-react'
import UploadCsvDialog from '@/components/upload-csv-dialog'
import AddTransactionDialog from '@/components/add-transaction-dialog'
import { compareDateOnly, formatDateOnly } from '@/lib/date-only'
import DemoCsvTip from '@/components/demo/csv-disabled'

// On phones the cards list starts with the newest 10; each tap adds 20 more
const PHONE_PAGE_FIRST = 10
const PHONE_PAGE_MORE = 20

function formatCurrency(amount: string | number) {
  return new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD' }).format(
    Number(amount)
  )
}

// The flag is written out here, not read from DEMO_MODE, so the bundler can drop the demo
// code from builds without it.
const CsvTip = process.env.NEXT_PUBLIC_DEMO_MODE === 'true' ? DemoCsvTip : Fragment

export default function DashboardPage() {
  const [uploadOpen, setUploadOpen] = useState(false)
  const [addOpen, setAddOpen] = useState(false)
  const [shown, setShown] = useState(PHONE_PAGE_FIRST) // phone cards shown so far

  const { data: transactions = [], isLoading, isError } = useQuery<Transaction[]>({
    queryKey: ['transactions'],
    queryFn: () => apiGet<Transaction[]>('/transactions'),
  })

  const sorted = [...transactions].sort(
    (a, b) => compareDateOnly(b.date, a.date)
  )

  const totalSpend = transactions
    .filter(t => t.transaction_type === 'debit')
    .reduce((sum, t) => sum + Number(t.amount), 0)

  const totalIncome = transactions
    .filter(t => t.transaction_type === 'credit')
    .reduce((sum, t) => sum + Number(t.amount), 0)

  return (
    <>
      <div className="grid grid-cols-2 md:grid-cols-3 gap-3 sm:gap-4 mb-6">
        <Card className="border-indigo-200 min-w-0">
          <CardHeader className="pb-1 px-4 sm:px-6">
            <CardTitle className="text-xs font-semibold uppercase tracking-wide text-indigo-500">
              Total Spend
            </CardTitle>
          </CardHeader>
          <CardContent className="px-4 sm:px-6">
            <p className="text-[clamp(1.05rem,5.2vw,1.5rem)] sm:text-2xl font-extrabold text-indigo-900 [overflow-wrap:anywhere]">
              {formatCurrency(totalSpend)}
            </p>
            <p className="text-xs text-gray-400 mt-0.5">All time</p>
          </CardContent>
        </Card>

        <Card className="border-indigo-200 min-w-0">
          <CardHeader className="pb-1 px-4 sm:px-6">
            <CardTitle className="text-xs font-semibold uppercase tracking-wide text-green-600">
              Total Income
            </CardTitle>
          </CardHeader>
          <CardContent className="px-4 sm:px-6">
            <p className="text-[clamp(1.05rem,5.2vw,1.5rem)] sm:text-2xl font-extrabold text-green-700 [overflow-wrap:anywhere]">
              {formatCurrency(totalIncome)}
            </p>
            <p className="text-xs text-gray-400 mt-0.5">All time</p>
          </CardContent>
        </Card>

        <div className="col-span-2 md:col-span-1">
        <CsvTip>
          <Card
            className="border-indigo-200 bg-indigo-500 cursor-pointer hover:bg-indigo-600 transition-colors h-full"
            onClick={() => setUploadOpen(true)}
          >
            <CardContent className="flex flex-col items-center justify-center h-full py-6 gap-1">
              <Upload className="w-6 h-6 text-white" />
              <p className="text-sm font-bold text-white">Upload CSV</p>
              {/* Demo accounts are not Chase or Discover, and CSV upload is off there */}
              {process.env.NEXT_PUBLIC_DEMO_MODE !== 'true' && (
                <p className="text-xs text-indigo-200">Chase · Discover</p>
              )}
            </CardContent>
          </Card>
        </CsvTip>
        </div>
      </div>

      <Card className="border-indigo-200">
        <CardHeader className="flex flex-col items-stretch gap-3 sm:flex-row sm:items-center sm:justify-between sm:space-y-0 pb-3 px-4 sm:px-6 border-b border-indigo-100">
          <div className="flex items-baseline justify-between gap-3 sm:contents">
            <CardTitle className="text-base text-indigo-900">Transactions</CardTitle>
            <span className="text-xs text-indigo-400 sm:hidden">{transactions.length} records</span>
          </div>
          <div className="flex items-center gap-3">
            <span className="hidden sm:inline text-xs text-indigo-400">{transactions.length} records</span>
            <Button
              size="sm"
              onClick={() => setAddOpen(true)}
              className="bg-indigo-500 hover:bg-indigo-600 text-white md:h-8 w-full sm:w-auto"
            >
              <Plus className="w-4 h-4 mr-1" /> Add transaction
            </Button>
          </div>
        </CardHeader>
        <CardContent className="p-0">
          {isLoading && (
            <p className="text-sm text-indigo-400 text-center py-10">Loading transactions…</p>
          )}
          {isError && (
            <p className="text-sm text-red-500 text-center py-10">
              Failed to load transactions.
            </p>
          )}
          {!isLoading && !isError && transactions.length === 0 && (
            <div className="text-center py-12">
              <p className="text-gray-500 text-sm mb-3">No transactions yet.</p>
              <CsvTip>
                <Button
                  onClick={() => setUploadOpen(true)}
                  className="bg-indigo-500 hover:bg-indigo-600 text-white text-sm"
                >
                  <Upload className="w-4 h-4 mr-1.5" /> Upload a CSV to get started
                </Button>
              </CsvTip>
            </div>
          )}
          {!isLoading && sorted.length > 0 && (
            <ul className="divide-y divide-indigo-100 md:hidden">
              {sorted.slice(0, shown).map(t => (
                <li key={t.id} className="flex items-start justify-between gap-3 px-4 py-3">
                  <div className="min-w-0 space-y-1.5">
                    <p className="font-medium text-gray-800 text-sm break-words">{t.description}</p>
                    <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
                      <span className="text-gray-500 text-xs">{formatDateOnly(t.date)}</span>
                      <Badge
                        variant="secondary"
                        className={
                          t.transaction_type === 'credit'
                            ? 'bg-green-50 text-green-700 border-green-200'
                            : 'bg-indigo-50 text-indigo-700 border-indigo-200'
                        }
                      >
                        {t.category}
                      </Badge>
                    </div>
                  </div>
                  <p
                    className={`shrink-0 text-right text-sm font-semibold ${
                      t.transaction_type === 'credit' ? 'text-green-600' : 'text-red-500'
                    }`}
                  >
                    {t.transaction_type === 'credit' ? '+' : '-'}
                    {formatCurrency(t.amount)}
                  </p>
                </li>
              ))}
            </ul>
          )}
          {!isLoading && sorted.length > PHONE_PAGE_FIRST && (
            <div className="flex flex-col items-center gap-2 border-t border-indigo-100 px-4 py-4 md:hidden">
              <p className="text-xs text-indigo-400">
                Showing {Math.min(shown, sorted.length)} of {sorted.length}
              </p>
              {shown < sorted.length && (
                <Button
                  variant="outline"
                  className="w-full border-indigo-200 text-indigo-700 hover:bg-indigo-50"
                  onClick={() => setShown(n => n + PHONE_PAGE_MORE)}
                >
                  Show more
                </Button>
              )}
            </div>
          )}
          {!isLoading && sorted.length > 0 && (
            <div className="hidden md:block">
            <Table>
              <TableHeader>
                <TableRow className="bg-indigo-50 hover:bg-indigo-50">
                  <TableHead className="text-indigo-500 text-xs uppercase tracking-wide">
                    Description
                  </TableHead>
                  <TableHead className="text-indigo-500 text-xs uppercase tracking-wide">
                    Date
                  </TableHead>
                  <TableHead className="text-indigo-500 text-xs uppercase tracking-wide">
                    Category
                  </TableHead>
                  <TableHead className="text-indigo-500 text-xs uppercase tracking-wide text-right">
                    Amount
                  </TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {sorted.map(t => (
                  <TableRow key={t.id} className="hover:bg-indigo-50/50">
                    <TableCell className="font-medium text-gray-800 text-sm max-w-[22rem] truncate" title={t.description}>
                      {t.description}
                    </TableCell>
                    <TableCell className="text-gray-500 text-sm">{formatDateOnly(t.date)}</TableCell>
                    <TableCell>
                      <Badge
                        variant="secondary"
                        className={
                          t.transaction_type === 'credit'
                            ? 'bg-green-50 text-green-700 border-green-200'
                            : 'bg-indigo-50 text-indigo-700 border-indigo-200'
                        }
                      >
                        {t.category}
                      </Badge>
                    </TableCell>
                    <TableCell
                      className={`text-right text-sm font-semibold ${
                        t.transaction_type === 'credit' ? 'text-green-600' : 'text-red-500'
                      }`}
                    >
                      {t.transaction_type === 'credit' ? '+' : '-'}
                      {formatCurrency(t.amount)}
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
            </div>
          )}
        </CardContent>
      </Card>

      <UploadCsvDialog open={uploadOpen} onOpenChange={setUploadOpen} />
      <AddTransactionDialog open={addOpen} onOpenChange={setAddOpen} />
    </>
  )
}
