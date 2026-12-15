@php
    // Ana sayfa kur şeridi: TCMB kurları ve fiyatları TL / USD / EUR görme düğmeleri (Yönetim > Döviz kurları)
    $kurSinif = \Paymenter\Extensions\Others\Yonetim\Kur::class;
    $kd = class_exists($kurSinif) ? $kurSinif::durum() : null;
    $paralar = \App\Models\Currency::orderByRaw("code = 'TRY' desc")->orderBy('code')->get();
    $secili = session('currency', config('settings.default_currency'));
@endphp
@if ($kd && $kd['serit'] && $paralar->count() > 1)
<div class="mx-auto mb-8 flex max-w-3xl flex-col items-center justify-between gap-3 rounded-2xl border border-neutral bg-background-secondary px-4 py-3 text-sm sm:flex-row">
    <div class="flex flex-wrap items-center justify-center gap-x-4 gap-y-1">
        <span class="inline-flex items-center gap-1 font-semibold"><x-ri-exchange-dollar-line class="size-4 text-primary" /> Güncel kur</span>
        @foreach (['USD' => '$', 'EUR' => '€'] as $kod => $sem)
            @if ($kd['kurlar'][$kod])
            <span class="whitespace-nowrap">1 {{ $sem }} = <b>{{ number_format($kd['kurlar'][$kod], 2, ',', '.') }} ₺</b></span>
            @endif
        @endforeach
        @if ($kd['tarih'])<span class="text-xs text-base/50">TCMB · {{ $kd['tarih'] }}</span>@endif
    </div>
    <div class="flex items-center gap-1" role="group" aria-label="Fiyat para birimi">
        @foreach ($paralar as $p)
        <a href="{{ route('yonetim.para-birimi', $p->code) }}"
            class="rounded-lg px-3 py-1 font-semibold transition {{ $p->code === $secili ? 'bg-primary text-white' : 'border border-neutral hover:border-primary' }}">
            {{ ['TRY' => '₺ TL', 'USD' => '$ USD', 'EUR' => '€ EUR'][$p->code] ?? $p->code }}
        </a>
        @endforeach
    </div>
</div>
@endif
