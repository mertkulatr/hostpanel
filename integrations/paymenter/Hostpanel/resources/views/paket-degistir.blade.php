<div>
    <x-filament::modal id="hp-paket-degistir" width="2xl">
        <x-slot name="trigger">
            <x-filament::button color="gray" icon="ri-arrow-up-down-line">Paketi değiştir</x-filament::button>
        </x-slot>
        <x-slot name="heading">Paketi değiştir (yükselt / düşür)</x-slot>
        <x-slot name="description">Mevcut paket: <b>{{ $hizmet->product->name }}</b>. Hostpanel'deki siteler, veritabanları ve e-postalar korunur; yalnızca kotalar ve haklar değişir.</x-slot>

        <div class="flex flex-col gap-4">
            <label class="flex flex-col gap-1 text-sm">
                <span class="font-medium">Yeni paket</span>
                <select wire:model.live="hedef" class="fi-select-input block w-full rounded-lg border border-gray-300 bg-white px-3 py-2 text-sm dark:border-white/10 dark:bg-white/5">
                    <option value="">Paket seçin…</option>
                    @foreach($adaylar as $a)
                        <option value="{{ $a->id }}">{{ $a->name }}</option>
                    @endforeach
                </select>
                @if($adaylar->isEmpty())<span class="text-xs text-gray-500">Bu sunucuda başka paket yok.</span>@endif
            </label>

            @if($kontrol)
                @php($k = $kontrol['kullanim'])
                @php($pk = $kontrol['paket'])
                @if($pk)
                    <div class="rounded-lg border border-gray-200 p-3 text-sm dark:border-white/10">
                        <div class="mb-1 font-medium">{{ $secili->name }} @if($kontrol['yon'] === 'yukselt')<span class="ms-1 rounded bg-success-500/15 px-1.5 py-0.5 text-xs text-success-600 dark:text-success-400">yükseltme</span>@elseif($kontrol['yon'] === 'dusur')<span class="ms-1 rounded bg-warning-500/15 px-1.5 py-0.5 text-xs text-warning-600 dark:text-warning-400">düşürme</span>@endif</div>
                        <div class="grid grid-cols-1 gap-x-6 gap-y-1 sm:grid-cols-2">
                            <div>Hesap türü: <b>{{ $pk['tur'] }}</b></div>
                            <div>Web disk: <b>{{ $pk['disk_mb'] ? \Paymenter\Extensions\Servers\Hostpanel\Hostpanel::boyut($pk['disk_mb']) : 'sınırsız' }}</b>@if($k) <span class="text-gray-500">(kullanılan {{ \Paymenter\Extensions\Servers\Hostpanel\Hostpanel::boyut($pk['mail_mb'] ? $k['web_mb'] : $k['web_mb'] + $k['posta_mb']) }})</span>@endif</div>
                            <div>E-posta disk: <b>{{ $pk['mail_mb'] ? \Paymenter\Extensions\Servers\Hostpanel\Hostpanel::boyut($pk['mail_mb']) : 'web ile ortak' }}</b>@if($k && $pk['mail_mb']) <span class="text-gray-500">(kullanılan {{ \Paymenter\Extensions\Servers\Hostpanel\Hostpanel::boyut($k['posta_mb']) }})</span>@endif</div>
                            <div>Site hakkı: <b>{{ $pk['max_sites'] ?: 'sınırsız' }}</b>@if($k) <span class="text-gray-500">(var: {{ $k['site'] }})</span>@endif</div>
                            <div>Posta kutusu: <b>{{ $pk['max_mailboxes'] ?: 'sınırsız' }}</b>@if($k) <span class="text-gray-500">(var: {{ $k['kutu'] }})</span>@endif</div>
                        </div>
                    </div>
                @endif
                @if($kontrol['uygun'])
                    <div class="rounded-lg bg-success-500/10 p-3 text-sm text-success-700 dark:text-success-400">Mevcut kullanım bu pakete sığıyor; geçiş veri kaybı olmadan yapılabilir.</div>
                @else
                    <div class="rounded-lg bg-danger-500/10 p-3 text-sm text-danger-700 dark:text-danger-400">
                        <div class="mb-1 font-medium">Bu pakete geçilemez:</div>
                        <ul class="list-disc ps-5">@foreach($kontrol['sorunlar'] as $m)<li>{{ $m }}</li>@endforeach</ul>
                    </div>
                @endif
                @unless($planVar)<div class="text-sm text-danger-600">Seçilen paketin fiyat planı yok.</div>@endunless
            @endif

            <label class="flex items-start gap-2 text-sm">
                <input type="checkbox" wire:model="fiyat" class="mt-0.5 rounded border-gray-300">
                <span>Hizmet fiyatını yeni pakete göre güncelle <span class="block text-xs text-gray-500">Bekleyen yenileme faturası varsa o da yeni fiyata çekilir. Kapalıysa mevcut fiyat korunur.</span></span>
            </label>

            @if($hata)<div class="rounded-lg bg-danger-500/10 p-3 text-sm text-danger-700 dark:text-danger-400">{{ $hata }}</div>@endif
        </div>

        <x-slot name="footerActions">
            <x-filament::button wire:click="uygula" wire:loading.attr="disabled" :disabled="!$secili || ($kontrol && !$kontrol['uygun']) || !$planVar">
                <span wire:loading.remove wire:target="uygula">Paketi değiştir</span>
                <span wire:loading wire:target="uygula">Uygulanıyor…</span>
            </x-filament::button>
            <x-filament::button color="gray" x-on:click="close">Vazgeç</x-filament::button>
        </x-slot>
    </x-filament::modal>
</div>
