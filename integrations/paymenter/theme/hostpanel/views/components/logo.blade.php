{{-- Logo: Ayarlar > Genel'de yüklenen logo; yoksa HostPanel simgesi (satır içi SVG, ek istek yok) --}}
@php
$lightLogo = config('settings.logo');
$darkLogo = config('settings.logo_dark');
$hpId = 'hpg' . substr(md5(uniqid('', true)), 0, 6);
@endphp

@if ($lightLogo && $darkLogo)
<img src="{{ Storage::url($lightLogo) }}" alt="{{ config('app.name') }}" {{ $attributes->merge(['class' => 'w-auto inline-block dark:hidden']) }}>
<img src="{{ Storage::url($darkLogo) }}" alt="{{ config('app.name') }}" {{ $attributes->merge(['class' => 'w-auto hidden dark:inline-block']) }}>
@elseif ($lightLogo)
<img src="{{ Storage::url($lightLogo) }}" alt="{{ config('app.name') }}" {{ $attributes->merge(['class' => 'w-auto inline-block']) }}>
@elseif ($darkLogo)
<img src="{{ Storage::url($darkLogo) }}" alt="{{ config('app.name') }}" {{ $attributes->merge(['class' => 'w-auto inline-block']) }}>
@else
<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" role="img" aria-label="{{ config('app.name') }}" {{ $attributes->merge(['class' => 'w-auto inline-block aspect-square']) }}>
    <defs><linearGradient id="{{ $hpId }}" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#2563eb"/><stop offset="1" stop-color="#0d9488"/></linearGradient></defs>
    <rect width="64" height="64" rx="15" fill="url(#{{ $hpId }})"/>
    <g fill="#fff"><rect x="13" y="14" width="38" height="10" rx="3.5"/><rect x="13" y="27" width="38" height="10" rx="3.5" fill-opacity=".88"/><rect x="13" y="40" width="38" height="10" rx="3.5" fill-opacity=".76"/></g>
    <g fill="#22c55e"><circle cx="19.5" cy="19" r="2.2"/><circle cx="19.5" cy="32" r="2.2"/><circle cx="19.5" cy="45" r="2.2"/></g>
    <g fill="#1e3a8a" fill-opacity=".35"><rect x="34" y="17.8" width="12" height="2.4" rx="1.2"/><rect x="34" y="30.8" width="12" height="2.4" rx="1.2"/><rect x="34" y="43.8" width="12" height="2.4" rx="1.2"/></g>
</svg>
@endif
