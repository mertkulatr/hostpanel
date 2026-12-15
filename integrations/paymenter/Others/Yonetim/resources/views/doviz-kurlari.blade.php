<x-filament-panels::page>
    @php($d = \Paymenter\Extensions\Others\Yonetim\Kur::durum())
    <div class="grid gap-4 sm:grid-cols-2">
        @foreach (['USD' => '$', 'EUR' => '€'] as $kod => $sem)
        <x-filament::section>
            <p class="text-sm text-gray-500">1 {{ $kod }} ({{ $sem }})</p>
            <p class="text-3xl font-bold">{{ $d['kurlar'][$kod] ? number_format($d['kurlar'][$kod], 4, ',', '.') . ' ₺' : '—' }}</p>
            @if ($d['marj'] && $d['kurlar'][$kod])
            <p class="text-sm text-gray-500">Fiyatlarda kullanılan: {{ number_format($d['kurlar'][$kod] / (1 + $d['marj'] / 100), 4, ',', '.') }} ₺ (%{{ $d['marj'] }} pay)</p>
            @endif
        </x-filament::section>
        @endforeach
    </div>
    <p class="text-sm text-gray-500">
        Kaynak: TCMB döviz satış kuru{{ $d['tarih'] ? ', ' . $d['tarih'] : '' }}.
        @if ($d['hata'])<span class="text-danger-600">Son deneme başarısız — {{ $d['hata'] }}</span>@endif
    </p>
    {{ $this->form }}
</x-filament-panels::page>
