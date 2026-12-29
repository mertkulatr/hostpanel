{{-- Sepet: sözleşmeleri okuma penceresi + onay kutusu + siparişi tamamla.
     Onay kutusu çekirdeğin Cart::$tos alanına bağlıdır; Yasal eklentisi tos olmadan checkout'u durdurur ve onayı kaydeder. --}}
@php
    $hpMetinler = \Paymenter\Extensions\Others\Yasal\Models\Metin::siparisMetinleri();
    $hpBilgi = \Paymenter\Extensions\Others\Yasal\Models\Metin::bilgiMetinleri(); // kabul istenmez (KVKK aydınlatma)
@endphp
<div class="flex flex-col gap-3 w-full col-span-1" x-data="{ acik: false, sekme: 0, sayi: {{ $hpMetinler->count() }} }"
    @yasal-onay-ac.window="acik = true; sekme = 0">
    <div class="rounded-lg border border-neutral bg-background p-3 text-sm">
        <p class="mb-2 font-semibold">Sözleşmeler</p>
        <ul class="mb-3 flex flex-col gap-1">
            @foreach ($hpMetinler as $i => $m)
            <li>
                <button type="button" @click="acik = true; sekme = {{ $i }}" class="inline-flex items-center gap-1.5 text-left text-primary hover:underline">
                    <x-ri-file-text-line class="size-4 shrink-0" /> {{ $m->baslik }}
                </button>
            </li>
            @endforeach
        </ul>
        <label class="flex cursor-pointer items-start gap-2">
            <input type="checkbox" wire:model.live="tos" class="mt-0.5 size-4 shrink-0 accent-primary">
            <span class="text-base/80">
                @foreach ($hpMetinler as $i => $m)<button type="button" @click.prevent="acik = true; sekme = {{ $i }}" class="font-semibold text-primary hover:underline">{{ $m->baslik }}</button>{{ $loop->remaining > 1 ? ', ' : ($loop->remaining === 1 ? ' ve ' : '') }}@endforeach
                metinlerini okudum, anladım ve kabul ediyorum.
            </span>
        </label>
        @error('tos')<p class="mt-1 text-xs text-red-500">{{ $message }}</p>@enderror
        @if ($hpBilgi->isNotEmpty())
        <p class="mt-3 border-t border-neutral pt-2 text-xs text-base/60">Kişisel verilerinizin nasıl işlendiği hakkında bilgi:
            @foreach ($hpBilgi as $m)<a href="{{ $m->url() }}" target="_blank" rel="noopener" class="font-semibold text-primary hover:underline">{{ $m->baslik }}</a>{{ $loop->last ? '.' : ', ' }}@endforeach
        </p>
        @endif
    </div>

    <p class="text-xs text-base/70">Siparişi tamamladığınızda sipariş özetindeki toplam tutarı <strong>ödeme yükümlülüğü</strong> altına girersiniz.</p>
    <div class="flex flex-row justify-end gap-2">
        <x-button.primary type="button" class="h-fit" wire:loading.attr="disabled"
            x-on:click="$wire.tos ? $wire.checkout() : (acik = true, sekme = 0)">
            <x-loading target="checkout" />
            <div wire:loading.remove wire:target="checkout">{{ __('product.checkout') }}</div>
        </x-button.primary>
    </div>

    <template x-teleport="body">
        <div x-show="acik" x-cloak x-transition.opacity class="fixed inset-0 z-[100] flex items-center justify-center bg-black/60 p-3 sm:p-6"
            @keydown.escape.window="acik = false" role="dialog" aria-modal="true" aria-labelledby="yasal-onay-baslik">
            <div @click.outside="acik = false" class="flex max-h-[92vh] w-full max-w-3xl flex-col overflow-hidden rounded-2xl border border-neutral bg-background-secondary shadow-2xl">
                <div class="flex shrink-0 items-center justify-between gap-3 border-b border-neutral px-5 py-4">
                    <h2 id="yasal-onay-baslik" class="text-lg font-bold">Hizmet sözleşmesi ve yasal metinler</h2>
                    <button type="button" @click="acik = false" class="rounded-md p-1 text-base/60 hover:text-primary" aria-label="Kapat"><x-ri-close-line class="size-6" /></button>
                </div>
                <div class="flex shrink-0 gap-1 overflow-x-auto border-b border-neutral px-3 pt-2">
                    @foreach ($hpMetinler as $i => $m)
                    <button type="button" @click="sekme = {{ $i }}; $refs.icerik.scrollTop = 0"
                        :class="sekme === {{ $i }} ? 'border-primary text-primary' : 'border-transparent text-base/60 hover:text-base'"
                        class="shrink-0 whitespace-nowrap border-b-2 px-3 py-2 text-sm font-semibold transition">{{ $m->baslik }}</button>
                    @endforeach
                </div>
                <div x-ref="icerik" class="min-h-0 flex-1 overflow-y-auto px-5 py-4">
                    @foreach ($hpMetinler as $i => $m)
                    <div x-show="sekme === {{ $i }}" class="hp-prose hp-yasal prose prose-sm max-w-none dark:prose-invert">
                        <p class="!mt-0 text-xs text-base/50">Sürüm {{ $m->surum }} · {{ $m->updated_at->translatedFormat('d M Y') }} ·
                            <a href="{{ $m->url() }}" target="_blank" rel="noopener">Ayrı sayfada aç</a></p>
                        {!! $m->html() !!}
                    </div>
                    @endforeach
                </div>
                <div class="flex shrink-0 flex-col gap-3 border-t border-neutral px-5 py-4 sm:flex-row sm:items-center sm:justify-between">
                    <p class="text-xs text-base/60">Onayınız; tarih, saat, IP adresi ve metin sürümüyle birlikte kaydedilir. Sipariş, <strong>ödeme yükümlülüğü</strong> doğurur.</p>
                    <div class="flex shrink-0 gap-2">
                        <button type="button" x-show="sekme < sayi - 1" @click="sekme++; $refs.icerik.scrollTop = 0"
                            class="rounded-md border border-neutral px-4 py-2 text-sm font-semibold transition hover:border-primary hover:text-primary">Sonraki metin</button>
                        <x-button.primary type="button" class="!w-auto" x-on:click="$wire.tos = true; acik = false; $wire.checkout()">
                            Okudum, kabul ediyorum
                        </x-button.primary>
                    </div>
                </div>
            </div>
        </div>
    </template>
</div>
