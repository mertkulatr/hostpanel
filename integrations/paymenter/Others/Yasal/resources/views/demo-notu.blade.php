{{-- Demo modu: satış ve üyelik kapalıyken neyin işlendiği --}}
@if (class_exists(\Paymenter\Extensions\Others\Yonetim\Demo::class) && \Paymenter\Extensions\Others\Yonetim\Demo::aktif())
@php
    $hpF = \Paymenter\Extensions\Others\Yasal\Yasal::class;
@endphp
<div class="mb-6 rounded-lg border border-warning/40 bg-warning/10 px-4 py-3 text-sm">
    <strong>Bu site bir tanıtım demosudur.</strong> Satış yapılmaz, yeni üyelik alınmaz. Sipariş ve ödemeye ilişkin bölümler yeni ziyaretçiler için uygulanmaz;
    mevcut müşterilerin sözleşmeleri ve hakları geçerliliğini korur. Demoyu gezerken yalnızca oturum ve güvenlik için gerekli çerezler ile sunucu
    erişim kayıtları (IP adresi, tarih, istenen sayfa, tarayıcı bilgisi) işlenir.
    @if ($hpF::firma('firma_unvan') !== '')Veri sorumlusu: {{ $hpF::firma('firma_unvan') }}.@endif
    @if ($hpF::firma('kvkk_eposta') !== '')Başvuru: {{ $hpF::firma('kvkk_eposta') }}@endif
</div>
@endif
