{{-- Demo modu şeridi (Yönetim > Demo modu) --}}
@php($hpDemo = \Paymenter\Extensions\Others\Yonetim\Demo::class)
@if (class_exists($hpDemo) && $hpDemo::aktif())
<div role="note" class="border-b border-warning/40 bg-warning/15 px-4 py-2.5 text-center text-sm font-medium text-base">
    <strong>Tanıtım demosu:</strong> Bu sitede satış yapılmaz, yeni üyelik alınmaz. Fiyatlar örnektir.
    <a href="{{ $hpDemo::github() }}" target="_blank" rel="noopener" class="font-semibold underline">GitHub</a>@if ($hpDemo::rehber() !== '') ·
    <a href="{{ $hpDemo::rehber() }}" target="_blank" rel="noopener" class="font-semibold underline">Kurulum rehberi</a>@endif
</div>
@endif
