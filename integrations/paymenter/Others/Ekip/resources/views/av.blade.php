@php $__u = $u ?? null; @endphp
<span class="ek-av {{ $cls ?? '' }}" style="--h: {{ \Paymenter\Extensions\Others\Ekip\Ekip::ton($__u?->id ?? ($id ?? 0)) }}" title="{{ $__u?->name ?? ($ad ?? '') }}">
    @if (!empty($ikon)){{ \Paymenter\Extensions\Others\Ekip\Ekip::ikon($ikon, '', 'font-size:1.15em') }}@else {{ $__u ? \Paymenter\Extensions\Others\Ekip\Ekip::basHarfler($__u) : mb_strtoupper(mb_substr($ad ?? '?', 0, 2)) }} @endif
    @if (!empty($on))<span class="on"></span>@endif
</span>
