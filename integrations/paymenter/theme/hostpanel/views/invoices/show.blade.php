<div class="container mt-8 sm:mt-14">
    <div @if ($checkPayment) wire:poll.5s="checkPaymentStatus" @endif>
        @if ($this->pay || $showPayModal)
        @include('invoices.partials.payment-modal')
        @endif

        {{-- durum ve işlemler --}}
        <div class="bg-background-secondary border border-neutral rounded-xl p-4 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
            <div>
                <p class="text-lg font-semibold">
                    {{ !$invoice->number && config('settings.invoice_proforma', false) ? __('invoices.proforma_invoice', ['id' => $invoice->id]) : __('invoices.invoice', ['id' => $invoice->number]) }}
                </p>
                <p class="text-sm text-base/70">{{ $invoice->formattedTotal }}
                    @if($invoice->due_at && $invoice->status == 'pending') · Son ödeme: {{ $invoice->due_at->translatedFormat('d.m.Y') }} @endif
                </p>
            </div>
            <div class="flex flex-wrap items-center gap-3">
                @if ($invoice->status == 'paid')
                <span class="rounded-full px-3 py-1 text-sm font-semibold bg-green-500/15 text-green-600">{{ __('invoices.paid') }}</span>
                @elseif ($invoice->status == 'pending')
                    @if($checkPayment || $invoice->transactions->where('status', \App\Enums\InvoiceTransactionStatus::Processing)->where('created_at', '>=', now()->subDays(1))->count() > 0)
                    <span class="text-yellow-600 flex items-center">{{ __('invoices.payment_processing') }}
                        <x-ri-loader-5-fill aria-hidden="true" class="size-5 ms-2 animate-spin" /></span>
                    @else
                    <x-button.primary wire:click="$set('showPayModal', true)" class="!w-fit" wire:loading.attr="disabled" wire:target="$set('showPayModal')">
                        <span wire:loading wire:target="pay">{{ __('invoices.transaction_statuses.processing') }}...</span>
                        <span wire:loading.remove wire:target="pay">{{ __('invoices.pay_now') }}</span>
                    </x-button.primary>
                    @endif
                @endif
                <button type="button" class="inline-flex items-center gap-1 rounded-lg border border-neutral px-3 py-2 text-sm hover:bg-background" wire:click="downloadPDF">
                    <x-ri-loader-5-fill class="size-4 animate-spin" wire:loading wire:target="downloadPDF" />
                    <x-ri-download-2-line class="size-4" wire:loading.remove wire:target="downloadPDF" />
                    {{ __('invoices.download_pdf') }}
                </button>
            </div>
        </div>

        {{-- belge (PDF ile aynı tasarım, her zaman açık renk kağıt) --}}
        <div class="mt-4 overflow-x-auto rounded-xl border border-neutral shadow-sm" style="background:#fff">
            <div style="min-width: 640px; padding: 40px 44px;">
                @include('yonetim::fatura-belge', ['invoice' => $invoice, 'ortam' => 'web'])
            </div>
        </div>

        <div class="bg-background-secondary border border-neutral p-6 rounded-xl mt-4 @if($invoice->transactions->isEmpty() && !(config('settings.notes_client_visible', false) && $invoice->adjustmentNotes->isNotEmpty())) hidden @endif">
            @if ($invoice->transactions->isNotEmpty())
            @php
                $hasRefunds = $invoice->transactions->contains(fn ($transaction) => $transaction->refunded_amount > 0);
            @endphp
            <div class="mt-2">
                <h2 class="text-2xl font-bold">{{ __('invoices.transactions') }}</h2>
                <div class="mt-4 overflow-x-auto">
                    <table class="w-full">
                        <thead class="bg-background border border-neutral rounded-lg">
                            <tr>
                                <th scope="col"
                                    class="p-4 text-xs font-semibold tracking-wider text-left uppercase rounded-l-lg">
                                    {{ __('invoices.date') }}
                                </th>
                                <th scope="col" class="p-4 text-xs font-semibold tracking-wider text-left uppercase">
                                    {{ __('invoices.transaction_id') }}
                                </th>
                                <th scope="col" class="p-4 text-xs font-semibold tracking-wider text-left uppercase">
                                    {{ __('invoices.gateway') }}
                                </th>
                                <th scope="col" class="p-4 text-xs font-semibold tracking-wider text-left uppercase">
                                    {{ __('invoices.amount') }}
                                </th>
                                @if($hasRefunds)
                                <th scope="col" class="p-4 text-xs font-semibold tracking-wider text-left uppercase">
                                    {{ __('invoices.refunded_amount') }}
                                </th>
                                @endif
                                <th scope="col"
                                    class="p-4 text-xs font-semibold tracking-wider text-left uppercase rounded-r-lg">
                                    {{ __('invoices.status') }}
                                </th>
                            </tr>
                        </thead>
                        <tbody>
                            @foreach ($invoice->transactions->sortByDesc('created_at') as $transaction)
                            <tr>
                                <td class="p-4 font-normal whitespace-nowrap">
                                    {{ $transaction->created_at->translatedFormat('d.m.Y H:i') }}
                                </td>
                                <td class="p-4 font-normal whitespace-nowrap">{{ $transaction->transaction_id }}
                                </td>
                                <td class="p-4 font-normal whitespace-nowrap">
                                    @if($transaction->is_credit_transaction)
                                    {{ __('invoices.paid_with_credits') }}
                                    @else
                                    {{ $transaction->gateway?->name }}
                                    @endif
                                </td>
                                <td class="p-4 font-normal whitespace-nowrap">{{ $transaction->formattedAmount }}
                                </td>
                                @if($hasRefunds)
                                <td class="p-4 font-normal whitespace-nowrap">
                                    @if($transaction->refunded_amount > 0)
                                    {{ $transaction->formattedRefundedAmount }}
                                    @else
                                    -
                                    @endif
                                </td>
                                @endif
                                <td class="p-4 font-normal whitespace-nowrap">
                                    @if($transaction->status == \App\Enums\InvoiceTransactionStatus::Succeeded)
                                    <span class="text-green-600 font-semibold">{{
                                    __('invoices.transaction_statuses.succeeded') }}</span>
                                    @elseif($transaction->status == \App\Enums\InvoiceTransactionStatus::Processing)
                                    <span class="text-yellow-600 font-semibold flex items-center">
                                        {{ __('invoices.transaction_statuses.processing') }}
                                        <x-ri-loader-5-fill aria-hidden="true"
                                            class="size-6 me-2 fill-yellow-600 animate-spin" />
                                    </span>
                                    @elseif($transaction->status == \App\Enums\InvoiceTransactionStatus::Failed)
                                    <span class="text-red-600 font-semibold">{{ __('invoices.transaction_statuses.failed')
                                    }}</span>
                                    @endif
                                </td>
                            </tr>
                            @endforeach
                        </tbody>
                    </table>
                </div>
            </div>
            @endif

            @php
                $clientAdjustmentNotes = $invoice->adjustmentNotes;
            @endphp
            @if (config('settings.notes_client_visible', false) && $clientAdjustmentNotes->isNotEmpty())
            <div class="mt-12">
                <h2 class="text-2xl font-bold">{{ __('invoices.ledger_adjustments') }}</h2>
                <div class="mt-4 overflow-x-auto">
                    <table class="w-full">
                        <thead class="bg-background border border-neutral rounded-lg">
                            <tr>
                                <th scope="col"
                                    class="p-4 text-xs font-semibold tracking-wider text-left uppercase rounded-l-lg">
                                    {{ __('invoices.date') }}
                                </th>
                                <th scope="col" class="p-4 text-xs font-semibold tracking-wider text-left uppercase">
                                    {{ __('invoices.type') }}
                                </th>
                                <th scope="col" class="p-4 text-xs font-semibold tracking-wider text-left uppercase">
                                    {{ __('invoices.status') }}
                                </th>
                                <th scope="col" class="p-4 text-xs font-semibold tracking-wider text-left uppercase">
                                    {{ __('invoices.description') }}
                                </th>
                                <th scope="col"
                                    class="p-4 text-xs font-semibold tracking-wider text-left uppercase rounded-r-lg">
                                    {{ __('invoices.amount') }}
                                </th>
                            </tr>
                        </thead>
                        <tbody>
                            @foreach ($clientAdjustmentNotes as $note)
                            <tr>
                                <td class="p-4 font-normal whitespace-nowrap">
                                    {{ $note->created_at->translatedFormat('d.m.Y H:i') }}
                                </td>
                                <td class="p-4 font-normal whitespace-nowrap">
                                    @if($note->type === \App\Enums\AdjustmentNoteType::Credit->value)
                                    <span class="text-green-600 font-semibold">{{ __('invoices.credit_note') }}</span>
                                    @elseif($note->type === \App\Enums\AdjustmentNoteType::Debit->value)
                                    <span class="text-red-600 font-semibold">{{ __('invoices.debit_note') }}</span>
                                    @endif
                                </td>
                                <td class="p-4 font-normal whitespace-nowrap">
                                    <span class="{{ $note->status === \App\Enums\AdjustmentNoteStatus::Voided ? 'text-red-600 line-through' : 'text-green-600' }}">
                                        {{ ucfirst($note->status instanceof \App\Enums\AdjustmentNoteStatus ? $note->status->value : $note->status) }}
                                    </span>
                                </td>
                                <td class="p-4 font-normal whitespace-nowrap">
                                    {{ $note->description }}
                                </td>
                                <td class="p-4 font-normal whitespace-nowrap">
                                    <span class="{{ $note->type === \App\Enums\AdjustmentNoteType::Credit->value ? 'text-green-600' : 'text-red-600' }}">
                                        {{ $note->formattedAmount }}
                                    </span>
                                </td>
                            </tr>
                            @endforeach
                        </tbody>
                    </table>
                </div>
            </div>
            @endif

        </div>
    </div>
</div>
