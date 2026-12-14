'use client'

import { useEffect, useState } from 'react'
import { useForm } from 'react-hook-form'
import { zodResolver } from '@hookform/resolvers/zod'
import { z } from 'zod'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { apiGet, apiPost, getSources } from '@/lib/api'
import { useAuth } from '@/lib/auth-context'
import type { NewTransaction, Transaction } from '@/lib/types'
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogFooter,
} from '@/components/ui/dialog'
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select'
import {
  Form,
  FormControl,
  FormField,
  FormItem,
  FormLabel,
  FormMessage,
} from '@/components/ui/form'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { todayDateOnly } from '@/lib/date-only'

interface Props {
  open: boolean
  onOpenChange: (open: boolean) => void
}

const CASH = 'Cash' // always offered, even if the user has no Cash transactions yet
const NO_SOURCE = 'none' // Radix Select items cannot have an empty value

const schema = z.object({
  amount: z
    .string()
    .trim()
    .refine(v => v !== '' && Number(v) > 0, 'Amount must be greater than 0'),
  transaction_type: z.enum(['debit', 'credit']),
  category: z.string().min(1, 'Choose a category'),
  description: z.string().trim().min(1, 'Description is required'),
  date: z.string().min(1, 'Date is required'),
  source: z.string(),
})

type FormValues = z.infer<typeof schema>

function defaults(): FormValues {
  return {
    amount: '',
    transaction_type: 'debit',
    category: '',
    description: '',
    date: todayDateOnly(),
    source: NO_SOURCE,
  }
}

const selectTriggerClass = 'border-indigo-200'
const labelClass = 'text-indigo-900'

export default function AddTransactionDialog({ open, onOpenChange }: Props) {
  const queryClient = useQueryClient()
  const [error, setError] = useState<string | null>(null)

  const form = useForm<FormValues>({
    resolver: zodResolver(schema),
    defaultValues: defaults(),
  })

  const { data: categories = [] } = useQuery<string[]>({
    queryKey: ['transaction-categories'],
    queryFn: () => apiGet<string[]>('/transactions/categories'),
    staleTime: Infinity,
    enabled: open,
  })

  // The user's own accounts. While loading, or if the call fails, only None and Cash show.
  // Keyed by user so one user's accounts are never shown to the next user in the same tab
  const { user } = useAuth()
  const { data: userSources } = useQuery<string[]>({
    queryKey: ['transaction-sources', user?.email],
    queryFn: getSources,
    enabled: open,
  })
  const sources = userSources?.includes(CASH) ? userSources : [...(userSources ?? []), CASH]

  // Fresh form (and a fresh "today") every time the dialog opens
  useEffect(() => {
    if (open) {
      form.reset(defaults())
      setError(null)
    }
  }, [open, form])

  async function onSubmit(values: FormValues) {
    setError(null)
    const body: NewTransaction = {
      amount: Number(values.amount),
      transaction_type: values.transaction_type,
      category: values.category,
      description: values.description,
      date: values.date,
      ...(values.source !== NO_SOURCE && { source: values.source }),
    }
    try {
      await apiPost<Transaction>('/transactions', body)
      await queryClient.invalidateQueries({ queryKey: ['transactions'] })
      await queryClient.invalidateQueries({ queryKey: ['transaction-sources'] })
      toast.success('Transaction added')
      onOpenChange(false)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not add transaction')
    }
  }

  const submitting = form.formState.isSubmitting

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-md">
        <DialogHeader>
          <DialogTitle className="text-indigo-900">Add transaction</DialogTitle>
        </DialogHeader>

        <Form {...form}>
          <form onSubmit={form.handleSubmit(onSubmit)} className="space-y-4">
            <div className="grid grid-cols-2 gap-3">
              <FormField
                control={form.control}
                name="amount"
                render={({ field }) => (
                  <FormItem>
                    <FormLabel className={labelClass}>Amount</FormLabel>
                    <FormControl>
                      <Input
                        type="number"
                        inputMode="decimal"
                        step="0.01"
                        min="0"
                        placeholder="0.00"
                        className="border-indigo-200"
                        {...field}
                      />
                    </FormControl>
                    <FormMessage />
                  </FormItem>
                )}
              />
              <FormField
                control={form.control}
                name="transaction_type"
                render={({ field }) => (
                  <FormItem>
                    <FormLabel className={labelClass}>Type</FormLabel>
                    <Select value={field.value} onValueChange={field.onChange}>
                      <FormControl>
                        <SelectTrigger className={selectTriggerClass}>
                          <SelectValue />
                        </SelectTrigger>
                      </FormControl>
                      <SelectContent>
                        <SelectItem value="debit">Debit</SelectItem>
                        <SelectItem value="credit">Credit</SelectItem>
                      </SelectContent>
                    </Select>
                    <FormMessage />
                  </FormItem>
                )}
              />
            </div>

            <FormField
              control={form.control}
              name="category"
              render={({ field }) => (
                <FormItem>
                  <FormLabel className={labelClass}>Category</FormLabel>
                  <Select value={field.value} onValueChange={field.onChange}>
                    <FormControl>
                      <SelectTrigger className={selectTriggerClass}>
                        <SelectValue placeholder="Select a category" />
                      </SelectTrigger>
                    </FormControl>
                    <SelectContent>
                      {categories.map(c => (
                        <SelectItem key={c} value={c}>
                          {c}
                        </SelectItem>
                      ))}
                    </SelectContent>
                  </Select>
                  <FormMessage />
                </FormItem>
              )}
            />

            <FormField
              control={form.control}
              name="description"
              render={({ field }) => (
                <FormItem>
                  <FormLabel className={labelClass}>Description</FormLabel>
                  <FormControl>
                    <Input placeholder="e.g. Lunch at Chipotle" className="border-indigo-200" {...field} />
                  </FormControl>
                  <FormMessage />
                </FormItem>
              )}
            />

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              <FormField
                control={form.control}
                name="date"
                render={({ field }) => (
                  <FormItem>
                    <FormLabel className={labelClass}>Date</FormLabel>
                    <FormControl>
                      <Input type="date" className="border-indigo-200" {...field} />
                    </FormControl>
                    <FormMessage />
                  </FormItem>
                )}
              />
              <FormField
                control={form.control}
                name="source"
                render={({ field }) => (
                  <FormItem>
                    <FormLabel className={labelClass}>Source (optional)</FormLabel>
                    <Select value={field.value} onValueChange={field.onChange}>
                      <FormControl>
                        <SelectTrigger className={selectTriggerClass}>
                          <SelectValue />
                        </SelectTrigger>
                      </FormControl>
                      <SelectContent>
                        <SelectItem value={NO_SOURCE}>None</SelectItem>
                        {sources.map(s => (
                          <SelectItem key={s} value={s}>
                            {s}
                          </SelectItem>
                        ))}
                      </SelectContent>
                    </Select>
                    <FormMessage />
                  </FormItem>
                )}
              />
            </div>

            {error && (
              <p className="text-sm text-red-600 bg-red-50 border border-red-200 rounded-md px-3 py-2">
                {error}
              </p>
            )}

            <DialogFooter>
              <Button
                type="button"
                variant="outline"
                onClick={() => onOpenChange(false)}
                disabled={submitting}
              >
                Cancel
              </Button>
              <Button
                type="submit"
                disabled={submitting}
                className="bg-indigo-500 hover:bg-indigo-600 text-white"
              >
                {submitting ? 'Adding…' : 'Add transaction'}
              </Button>
            </DialogFooter>
          </form>
        </Form>
      </DialogContent>
    </Dialog>
  )
}
