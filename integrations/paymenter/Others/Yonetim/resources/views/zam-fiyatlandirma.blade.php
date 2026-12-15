<x-filament-panels::page>
    @php
        $tl = fn ($v, $p) => number_format((float) $v, 2, ',', '.') . ' ' . $p;
    @endphp
    <x-filament::section>
        <p class="text-sm text-gray-600 dark:text-gray-300">
            Paymenter yenileme faturasını ürünün güncel fiyatından değil, <strong>hizmete kayıtlı fiyattan</strong> keser.
            Ürün fiyatını değiştirmek yalnızca yeni satışları etkiler. Mevcut müşterilere zam yapmak için hizmetleri seçin,
            yöntemi belirleyin, <strong>Önizle</strong> ile kontrol edip <strong>Zammı uygula</strong>ya basın.
            Yenileme faturası, bitiş tarihinden {{ (int) config('settings.cronjob_invoice', 7) }} gün önce kesilir.
        </p>
    </x-filament::section>

    {{ $this->form }}

    @if ($this->sonuc !== null)
        @php
            $hiz = collect($this->sonuc['hizmetler']);
            $deg = $hiz->where('degisir', true);
            $fiy = $this->sonuc['fiyatlar'];
        @endphp
        <x-filament::section>
            <x-slot name="heading">Önizleme — {{ $this->ozet() }}</x-slot>
            <x-slot name="description">
                {{ $hiz->count() }} hizmet bulundu, {{ $deg->count() }} hizmetin fiyatı değişecek.
                @if ($deg->where('fatura', '!=', null)->count())
                    {{ $deg->where('fatura', '!=', null)->count() }} hizmetin ödenmemiş yenileme faturası var
                    ({{ !empty($this->secim['faturalar']) ? 'güncellenecek' : 'eski fiyattan kalacak' }}).
                @endif
            </x-slot>

            @if ($deg->count())
                <div class="mb-4 flex flex-wrap gap-6 text-sm">
                    @foreach ($deg->groupBy('para') as $para => $s)
                        <div>
                            <span class="text-gray-500">Dönemlik toplam ({{ $para }}):</span>
                            <strong>{{ $tl($s->sum('eski'), $para) }} → {{ $tl($s->sum('yeni'), $para) }}</strong>
                        </div>
                    @endforeach
                </div>
                <div class="mb-4">{{ $this->uygulaAction }}</div>
            @endif

            @if ($hiz->count())
                <div class="overflow-x-auto">
                    <table class="w-full text-sm">
                        <thead>
                            <tr class="border-b border-gray-200 text-left text-gray-500 dark:border-white/10">
                                <th class="py-2 pr-3">#</th><th class="py-2 pr-3">Müşteri</th><th class="py-2 pr-3">Ürün / plan</th>
                                <th class="py-2 pr-3">Durum</th><th class="py-2 pr-3">Bitiş</th>
                                <th class="py-2 pr-3 text-right">Şu an</th><th class="py-2 pr-3 text-right">Yeni</th><th class="py-2">Not</th>
                            </tr>
                        </thead>
                        <tbody>
                            @foreach ($hiz->take(500) as $r)
                                <tr class="border-b border-gray-100 dark:border-white/5 {{ $r['degisir'] ? '' : 'opacity-60' }}">
                                    <td class="py-1.5 pr-3">
                                        <a class="text-primary-600 hover:underline" href="{{ \App\Admin\Resources\ServiceResource::getUrl('edit', ['record' => $r['id']]) }}">{{ $r['id'] }}</a>
                                    </td>
                                    <td class="py-1.5 pr-3">{{ $r['musteri'] }}</td>
                                    <td class="py-1.5 pr-3">{{ $r['urun'] }} <span class="text-gray-500">/ {{ $r['plan'] }}</span></td>
                                    <td class="py-1.5 pr-3">{{ $r['durum'] }}</td>
                                    <td class="py-1.5 pr-3">{{ $r['bitis'] ?? '—' }}</td>
                                    <td class="py-1.5 pr-3 text-right whitespace-nowrap">{{ $tl($r['eski'], $r['para']) }}</td>
                                    <td class="py-1.5 pr-3 text-right whitespace-nowrap font-semibold {{ $r['degisir'] ? ($r['yeni'] > $r['eski'] ? 'text-danger-600' : 'text-success-600') : '' }}">{{ $tl($r['yeni'], $r['para']) }}</td>
                                    <td class="py-1.5 text-gray-500">
                                        @if ($r['not']) {{ $r['not'] }}
                                        @elseif (!$r['degisir']) Değişmiyor
                                        @elseif ($r['fatura']) Ödenmemiş fatura #{{ $r['fatura']['fatura'] }} ({{ $tl($r['fatura']['tutar'], $r['para']) }})
                                        @endif
                                    </td>
                                </tr>
                            @endforeach
                        </tbody>
                    </table>
                    @if ($hiz->count() > 500)
                        <p class="mt-2 text-sm text-gray-500">İlk 500 hizmet gösteriliyor; uygulama tümünü kapsar.</p>
                    @endif
                </div>
            @else
                <p class="text-sm text-gray-500">Seçime uyan hizmet yok.</p>
            @endif

            @if (count($fiy))
                <h3 class="mt-6 mb-2 font-semibold">Ürün plan fiyatları (yeni satışlar)</h3>
                <table class="w-full text-sm">
                    <tbody>
                        @foreach ($fiy as $r)
                            <tr class="border-b border-gray-100 dark:border-white/5">
                                <td class="py-1.5 pr-3">{{ $r['urun'] }} <span class="text-gray-500">/ {{ $r['plan'] }}</span></td>
                                <td class="py-1.5 pr-3 text-right whitespace-nowrap">{{ $tl($r['eski'], $r['para']) }}</td>
                                <td class="py-1.5 text-right whitespace-nowrap font-semibold">{{ $tl($r['yeni'], $r['para']) }}</td>
                            </tr>
                        @endforeach
                    </tbody>
                </table>
                @if ($deg->isEmpty())
                    <div class="mt-4">{{ $this->uygulaAction }}</div>
                @endif
            @endif
        </x-filament::section>
    @endif

    @php($gecmis = \Paymenter\Extensions\Others\Yonetim\Zam::gecmis())
    <x-filament::section collapsible :collapsed="empty($gecmis)">
        <x-slot name="heading">Geçmiş</x-slot>
        @forelse ($gecmis as $g)
            <div class="flex flex-wrap items-center justify-between gap-3 border-b border-gray-100 py-2 text-sm last:border-0 dark:border-white/5">
                <div>
                    <strong>{{ \Illuminate\Support\Carbon::parse($g['zaman'])->format('d.m.Y H:i') }}</strong> — {{ $g['ozet'] ?? '' }}
                    <div class="text-gray-500">
                        {{ $g['kullanici'] ?? '-' }}: {{ count($g['hizmetler'] ?? []) }} hizmet, {{ count($g['fiyatlar'] ?? []) }} ürün fiyatı,
                        {{ count($g['faturalar'] ?? []) }} fatura
                        @if (!empty($g['geri_alindi'])) · <span class="text-warning-600">Geri alındı: {{ $g['geri_alindi'] }}</span>@endif
                    </div>
                </div>
                @if (empty($g['geri_alindi']))
                    {{ ($this->geriAlAction)(['dosya' => $g['dosya']]) }}
                @endif
            </div>
        @empty
            <p class="text-sm text-gray-500">Henüz toplu fiyat işlemi yapılmadı.</p>
        @endforelse
    </x-filament::section>

</x-filament-panels::page>
