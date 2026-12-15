{{-- Firma adı: "Hostpanel" ise iki renkli HostPanel yazısı --}}
@php($hpAd = (string) config('app.name'))
@if (mb_strtolower($hpAd) === 'hostpanel')
<span {{ $attributes }}>Host<span class="text-primary">Panel</span></span>
@else
<span {{ $attributes }}>{{ $hpAd }}</span>
@endif
