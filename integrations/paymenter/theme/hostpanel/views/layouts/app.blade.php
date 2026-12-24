<!DOCTYPE html>
<html lang="{{ str_replace('_', '-', app()->getLocale()) }}" @if(in_array(app()->getLocale(), config('app.rtl_locales'))) dir="rtl" @endif>

<head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <meta name="csrf-token" content="{{ csrf_token() }}">
    @php
        $hpSeoSinif = \Paymenter\Extensions\Others\Yonetim\Seo::class;
        $hpSeo = class_exists($hpSeoSinif) ? $hpSeoSinif::bilgi($title ?? null, $description ?? null, $image ?? null) : null;
        $hpAd = config('app.name', 'Paymenter');
    @endphp
    @if ($hpSeo)
    <title>{{ $hpSeo['title'] }}</title>
    <meta name="description" content="{{ $hpSeo['description'] }}">
    <meta name="robots" content="{{ $hpSeo['robots'] }}">
    @if ($hpSeo['canonical'])
    <link rel="canonical" href="{{ $hpSeo['canonical'] }}">
    <link rel="alternate" hreflang="tr" href="{{ $hpSeo['canonical'] }}">
    @endif
    <meta property="og:type" content="{{ $hpSeo['type'] }}">
    <meta property="og:site_name" content="{{ $hpSeoSinif::marka() }}">
    <meta property="og:locale" content="tr_TR">
    <meta property="og:title" content="{{ $hpSeo['title'] }}">
    <meta property="og:description" content="{{ $hpSeo['description'] }}">
    <meta property="og:url" content="{{ $hpSeo['canonical'] ?? url()->current() }}">
    <meta property="og:image" content="{{ $hpSeo['image'] }}">
    <meta property="og:image:alt" content="{{ $hpSeo['title'] }}">
    <meta name="twitter:card" content="summary_large_image">
    <meta name="twitter:title" content="{{ $hpSeo['title'] }}">
    <meta name="twitter:description" content="{{ $hpSeo['description'] }}">
    <meta name="twitter:image" content="{{ $hpSeo['image'] }}">
    @if (filled(theme('seo_google', '')))<meta name="google-site-verification" content="{{ theme('seo_google') }}">@endif
    @if (filled(theme('seo_bing', '')))<meta name="msvalidate.01" content="{{ theme('seo_bing') }}">@endif
    @if (filled(theme('seo_yandex', '')))<meta name="yandex-verification" content="{{ theme('seo_yandex') }}">@endif
    @foreach ($hpSeo['jsonld'] as $hpLd)
    <script type="application/ld+json">{!! json_encode($hpLd, JSON_UNESCAPED_UNICODE | JSON_UNESCAPED_SLASHES | JSON_HEX_TAG) !!}</script>
    @endforeach
    @else
    <title>{{ $hpAd }}@isset($title) - {{ $title }}@endisset</title>
    @isset($description)<meta content="{{ $description }}" name="description">@endisset
    @endif
    <link rel="preconnect" href="https://fonts.bunny.net" crossorigin>
    <link href="https://fonts.bunny.net/css?family=plus-jakarta-sans:400,500,600,700,800&display=swap" rel="stylesheet">
    @livewireStyles
    @vite(['themes/' . config('settings.theme') . '/js/app.js', 'themes/' . config('settings.theme') . '/css/app.css'], config('settings.theme'))
    @include('layouts.colors')

    @if (config('settings.favicon'))
    <link rel="icon" href="{{ Storage::url(config('settings.favicon')) }}">
    @else
    <link rel="icon" href="{{ asset('marka/favicon.svg') }}" type="image/svg+xml">
    <link rel="icon" href="{{ asset('marka/favicon-32.png') }}" sizes="32x32" type="image/png">
    @endif
    <link rel="apple-touch-icon" href="{{ asset('marka/apple-touch-icon.png') }}">
    <link rel="manifest" href="{{ asset('marka/site.webmanifest') }}">
    <meta name="theme-color" content="{{ theme('primary') }}">
    <meta name="format-detection" content="telephone=no">

    {!! hook('head') !!}
</head>

<body class="w-full bg-background text-base min-h-screen flex flex-col antialiased"
    x-cloak
    x-data="{
        theme: $persist('system').as('theme_mode'),
        systemDark: window.matchMedia('(prefers-color-scheme: dark)').matches,
        init() {
            window.matchMedia('(prefers-color-scheme: dark)').addEventListener('change', e => {
                this.systemDark = e.matches;
            });
        },
        get isDark() {
            return this.theme === 'dark' || (this.theme === 'system' && this.systemDark);
        }
    }"
    :class="{'dark': isDark}"
>
    <a href="#icerik" class="sr-only focus:not-sr-only focus:fixed focus:left-3 focus:top-3 focus:z-50 focus:rounded-md focus:bg-background focus:px-3 focus:py-2 focus:shadow">İçeriğe geç</a>
    {!! hook('body') !!}
    @php($hpSidebar = isset($sidebar) && $sidebar)
    @php($hpTopbar = !$hpSidebar && filled(theme('topbar_text')))
    <x-navigation :topbar="$hpTopbar" />
    <div class="w-full flex flex-grow">
        @if (isset($sidebar) && $sidebar)
        <x-navigation.sidebar title="$title" />
        @endif
        <div class="{{ (isset($sidebar) && $sidebar) ? 'md:ml-64 rtl:ml-0 rtl:md:mr-64' : '' }} flex flex-col flex-grow overflow-auto">
            <main id="icerik" class="{{ $hpTopbar ? 'mt-16 md:mt-[6.25rem]' : 'mt-16' }} grow">
                @unless ($hpSidebar)<x-demo-serit />@endunless
                {{ $slot }}
            </main>
            <x-notification />
            <x-confirmation />
            <div class="flex">
                <x-navigation.footer :compact="$hpSidebar" />
            </div>
        </div>
        <x-impersonating />
    </div>
    @if (filled(theme('whatsapp')) && !(class_exists(\Paymenter\Extensions\Others\Yonetim\Demo::class) && \Paymenter\Extensions\Others\Yonetim\Demo::aktif()))
    <a href="https://wa.me/{{ preg_replace('/\D/', '', theme('whatsapp')) }}" target="_blank" rel="noopener" aria-label="WhatsApp"
        class="fixed bottom-5 right-5 z-30 flex size-14 items-center justify-center rounded-full bg-[#25D366] text-white shadow-xl transition hover:scale-105">
        <x-ri-whatsapp-line class="size-7" />
    </a>
    @endif
    @livewireScriptConfig
    {!! hook('footer') !!}
</body>

</html>
