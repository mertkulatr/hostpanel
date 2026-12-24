@props(['compact' => false])
@php
    $hpDemo = class_exists(\Paymenter\Extensions\Others\Yonetim\Demo::class) && \Paymenter\Extensions\Others\Yonetim\Demo::aktif();
    $hpPages = class_exists(\Paymenter\Extensions\Others\SiteEditor\Models\Page::class) ? \Paymenter\Extensions\Others\SiteEditor\Models\Page::links('show_in_footer') : collect();
    $hpYasal = class_exists(\Paymenter\Extensions\Others\Yasal\Models\Metin::class) && \Paymenter\Extensions\Others\Yasal\Yasal::aktif()
        ? \Paymenter\Extensions\Others\Yasal\Models\Metin::yayinda('altbilgi') : collect();
    $hpCats = \App\Models\Category::whereNull('parent_id')->whereHas('products', fn ($q) => $q->where('hidden', false))->orderBy('sort')->limit(6)->get(['name', 'slug']);
    $hpSocial = collect(['instagram' => 'ri-instagram-line', 'x' => 'ri-twitter-x-line', 'facebook' => 'ri-facebook-circle-line', 'linkedin' => 'ri-linkedin-box-line', 'youtube' => 'ri-youtube-line'])
        ->filter(fn ($i, $k) => filled(theme('social_' . $k)));
@endphp
<footer class="w-full {{ $compact ? 'mt-16' : 'mt-24' }} border-t border-neutral bg-background-secondary">
    @unless ($compact)
    <div class="container grid gap-10 py-14 md:grid-cols-2 lg:grid-cols-4">
        <div class="flex flex-col gap-4">
            <a href="{{ route('home') }}" class="flex items-center gap-2" wire:navigate>
                <x-logo class="h-9" />
                @if(theme('logo_display', 'logo-and-name') != 'logo-only')
                <x-marka-adi class="text-xl font-extrabold tracking-tight" />
                @endif
            </a>
            @if (filled(theme('footer_about')))
            <p class="text-sm leading-relaxed text-base/60">{{ theme('footer_about') }}</p>
            @endif
            @if ($hpSocial->isNotEmpty())
            <div class="flex gap-2">
                @foreach ($hpSocial as $k => $icon)
                <a href="{{ theme('social_' . $k) }}" target="_blank" rel="noopener" aria-label="{{ ucfirst($k) }}"
                    class="flex size-9 items-center justify-center rounded-lg border border-neutral bg-background text-base/70 transition hover:border-primary/40 hover:text-primary">
                    <x-dynamic-component :component="$icon" class="size-5" />
                </a>
                @endforeach
            </div>
            @endif
        </div>

        <div>
            <h3 class="text-sm font-bold uppercase tracking-wider text-base/50">Hizmetler</h3>
            <ul class="mt-4 space-y-2 text-sm">
                @forelse ($hpCats as $c)
                <li><a href="{{ route('category.show', ['category' => $c->slug]) }}" wire:navigate class="text-base/70 hover:text-primary">{{ $c->name }}</a></li>
                @empty
                <li class="text-base/50">—</li>
                @endforelse
            </ul>
        </div>

        <div>
            <h3 class="text-sm font-bold uppercase tracking-wider text-base/50">Kurumsal</h3>
            <ul class="mt-4 space-y-2 text-sm">
                @foreach ($hpPages as $p)
                <li><a href="{{ route('site.page', $p->slug) }}" wire:navigate class="text-base/70 hover:text-primary">{{ $p->title }}</a></li>
                @endforeach
                @auth
                <li><a href="{{ route('dashboard') }}" wire:navigate class="text-base/70 hover:text-primary">Müşteri paneli</a></li>
                @else
                <li><a href="{{ route('login') }}" wire:navigate class="text-base/70 hover:text-primary">Müşteri girişi</a></li>
                @endauth
                @if(!config('settings.tickets_disabled', false) && (!$hpDemo || auth()->check()))
                <li><a href="{{ route('tickets.create') }}" wire:navigate class="text-base/70 hover:text-primary">Destek talebi</a></li>
                @endif
            </ul>
        </div>

        <div>
            <h3 class="text-sm font-bold uppercase tracking-wider text-base/50">{{ $hpDemo ? 'Proje' : 'İletişim' }}</h3>
            <ul class="mt-4 space-y-3 text-sm text-base/70">
                @if ($hpDemo)
                <li><a href="{{ \Paymenter\Extensions\Others\Yonetim\Demo::github() }}" target="_blank" rel="noopener" class="hover:text-primary">GitHub</a></li>
                @if (\Paymenter\Extensions\Others\Yonetim\Demo::rehber() !== '')
                <li><a href="{{ \Paymenter\Extensions\Others\Yonetim\Demo::rehber() }}" target="_blank" rel="noopener" class="hover:text-primary">Kurulum rehberi</a></li>
                @endif
                @else
                @if (filled(theme('contact_phone')))
                <li class="flex gap-2"><x-ri-phone-line class="size-5 shrink-0 text-primary" /><a href="tel:{{ preg_replace('/[^\d+]/', '', theme('contact_phone')) }}" class="hover:text-primary">{{ theme('contact_phone') }}</a></li>
                @endif
                @if (filled(theme('contact_email')))
                <li class="flex gap-2"><x-ri-mail-line class="size-5 shrink-0 text-primary" /><a href="mailto:{{ theme('contact_email') }}" class="hover:text-primary break-all">{{ theme('contact_email') }}</a></li>
                @endif
                @if (filled(theme('contact_address')))
                <li class="flex gap-2"><x-ri-map-pin-line class="size-5 shrink-0 text-primary" /><span>{!! nl2br(e(theme('contact_address'))) !!}</span></li>
                @endif
                @if (blank(theme('contact_phone')) && blank(theme('contact_email')) && blank(theme('contact_address')))
                <li class="text-base/50">İletişim bilgilerini Ayarlar &gt; Tema bölümünden ekleyin.</li>
                @endif
                @endif
            </ul>
        </div>
    </div>
    @endunless
    <div class="border-t border-neutral">
        <div class="container flex flex-col items-center justify-between gap-3 py-5 text-xs text-base/50 md:flex-row">
            <span>{{ __('general.copyright', ['year' => date('Y'), 'app_name' => config('app.name')]) }}</span>
            @if ($hpYasal->isNotEmpty())
            <nav aria-label="Yasal bilgiler" class="flex flex-wrap justify-center gap-x-4 gap-y-1">
                @foreach ($hpYasal as $y)
                <a href="{{ route('yasal.goster', $y->slug) }}" wire:navigate class="hover:text-primary">{{ $y->baslik }}</a>
                @endforeach
            </nav>
            @endif
        </div>
    </div>
</footer>
