<div class="space-y-5 text-left">
    @if ($instructions)
        <div class="rounded-lg border border-neutral bg-background-secondary p-4 text-sm">{!! nl2br(e($instructions)) !!}</div>
    @endif

    <div>
        <h3 class="mb-2 text-sm font-semibold uppercase tracking-wide text-base/60">Banka hesaplarımız</h3>
        <div class="grid gap-3">
            @forelse ($accounts as $a)
                <div class="rounded-lg border border-neutral p-4" x-data="{ copied: false }">
                    @if ($a['bank'])<div class="font-semibold">{{ $a['bank'] }}</div>@endif
                    @if ($a['holder'])<div class="text-sm text-base/70">{{ $a['holder'] }}</div>@endif
                    <div class="mt-2 flex flex-wrap items-center gap-2">
                        <code class="rounded bg-background-secondary px-2 py-1 font-mono text-sm">{{ $a['iban'] }}</code>
                        <button type="button" class="text-sm font-medium text-primary"
                            x-on:click="navigator.clipboard.writeText(@js(str_replace(' ', '', $a['iban']))); copied = true; setTimeout(() => copied = false, 1500)">
                            <span x-show="!copied">IBAN'ı kopyala</span><span x-show="copied" x-cloak>Kopyalandı</span>
                        </button>
                    </div>
                </div>
            @empty
                <div class="text-sm text-base/60">Banka hesabı henüz tanımlanmadı.</div>
            @endforelse
        </div>
    </div>

    <div class="grid gap-3 rounded-lg border border-primary/40 bg-primary/5 p-4 sm:grid-cols-2">
        <div><div class="text-xs uppercase tracking-wide text-base/60">Ödenecek tutar</div>
            <div class="text-lg font-semibold">{{ number_format((float) $total, 2, ',', '.') }} {{ $invoice->currency_code }}</div></div>
        <div><div class="text-xs uppercase tracking-wide text-base/60">Açıklamaya yazın</div>
            <div class="font-mono text-lg font-semibold">{{ $reference }}</div></div>
    </div>

    @foreach ($notices as $n)
        <div class="rounded-lg border p-3 text-sm {{ $n->status === 'approved' ? 'border-green-500/40' : ($n->status === 'rejected' ? 'border-red-500/40' : 'border-amber-500/40') }}">
            <b>{{ $n->status === 'approved' ? 'Onaylandı' : ($n->status === 'rejected' ? 'Reddedildi' : 'Bildiriminiz alındı, kontrol ediliyor') }}</b>
            · {{ number_format((float) $n->amount, 2, ',', '.') }} {{ $invoice->currency_code }} · {{ $n->paid_at->format('d.m.Y') }} · {{ $n->sender }}
            @if ($n->status === 'rejected' && $n->admin_note)<div class="mt-1 text-base/70">{{ $n->admin_note }}</div>@endif
        </div>
    @endforeach

    <form method="POST" action="{{ route('extensions.gateways.havaleeft.notify', $invoice) }}" class="space-y-3 rounded-lg border border-neutral p-4">
        @csrf
        <h3 class="font-semibold">Ödeme bildirimi</h3>
        <p class="text-sm text-base/60">Ödemeyi yaptıktan sonra bilgileri gönderin. Hesabımıza geçtiğini kontrol edip onayladığımızda hizmetiniz otomatik açılır.</p>
        <div class="grid gap-3 sm:grid-cols-2">
            <label class="block text-sm">Gönderen ad soyad / firma
                <input name="sender" required maxlength="120" value="{{ old('sender', $invoice->user->name) }}" class="mt-1 w-full rounded-md border border-neutral bg-background-secondary px-3 py-2"></label>
            <label class="block text-sm">Gönderdiğiniz banka
                <input name="bank" maxlength="120" class="mt-1 w-full rounded-md border border-neutral bg-background-secondary px-3 py-2"></label>
            <label class="block text-sm">Tutar ({{ $invoice->currency_code }})
                <input name="amount" required type="number" step="0.01" min="0.01" value="{{ number_format((float) $total, 2, '.', '') }}" class="mt-1 w-full rounded-md border border-neutral bg-background-secondary px-3 py-2"></label>
            <label class="block text-sm">Ödeme tarihi
                <input name="paid_at" required type="date" max="{{ now()->format('Y-m-d') }}" value="{{ now()->format('Y-m-d') }}" class="mt-1 w-full rounded-md border border-neutral bg-background-secondary px-3 py-2"></label>
        </div>
        <label class="block text-sm">Not (isteğe bağlı)
            <textarea name="note" maxlength="500" rows="2" class="mt-1 w-full rounded-md border border-neutral bg-background-secondary px-3 py-2"></textarea></label>
        <button class="rounded-md bg-primary px-4 py-2 font-semibold text-white hover:opacity-90">Ödeme bildirimini gönder</button>
    </form>
</div>
