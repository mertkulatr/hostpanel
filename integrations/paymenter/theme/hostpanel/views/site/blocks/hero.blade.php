@php
    $style = $d['style'] ?? 'gradient';
    $dark = $style === 'dark';
    $img = !empty($d['image']) ? Storage::disk('public')->url($d['image']) : null;
@endphp
<section class="{{ $style === 'plain' ? 'bg-background' : ($dark ? 'hp-hero-dark text-white' : 'hp-hero-gradient') }} border-b border-neutral">
    <div class="container {{ $img ? 'grid items-center gap-12 lg:grid-cols-2' : '' }} {{ $style === 'plain' ? 'py-14 md:py-16' : 'py-20 md:py-28' }}">
        <div class="{{ $img ? '' : 'mx-auto max-w-3xl text-center' }}">
            @if (!empty($d['badge']))
            <span class="hp-eyebrow {{ $dark ? '!border-white/20 !bg-white/10 !text-white' : '' }}"><x-ri-sparkling-2-line class="size-4" />{{ $d['badge'] }}</span>
            @endif
            <h1 class="mt-5 text-4xl font-extrabold leading-tight tracking-tight md:text-5xl lg:text-6xl {{ $dark ? 'text-white' : 'text-base' }}">{{ $d['title'] ?? '' }}</h1>
            @if (!empty($d['subtitle']))
            <p class="mt-5 text-lg leading-relaxed md:text-xl {{ $dark ? 'text-white/75' : 'text-base/65' }}">{{ $d['subtitle'] }}</p>
            @endif
            @if (!empty($d['primary_text']) || !empty($d['secondary_text']))
            <div class="mt-8 flex flex-wrap gap-3 {{ $img ? '' : 'justify-center' }}">
                @if (!empty($d['primary_text']))
                <a href="{{ $d['primary_url'] ?? '#' }}" class="hp-btn-primary px-6 py-3.5 text-base">{{ $d['primary_text'] }} <x-ri-arrow-right-line class="size-5" /></a>
                @endif
                @if (!empty($d['secondary_text']))
                <a href="{{ $d['secondary_url'] ?? '#' }}" class="hp-btn-ghost px-6 py-3.5 text-base {{ $dark ? '!bg-white/10 !text-white !border-white/20' : '' }}">{{ $d['secondary_text'] }}</a>
                @endif
            </div>
            @endif
        </div>
        @if ($img)
        <div class="relative">
            <div class="absolute -inset-4 rounded-3xl bg-primary/10 blur-2xl"></div>
            <img src="{{ $img }}" alt="{{ $d['title'] ?? config('app.name') }}" fetchpriority="high" class="relative w-full rounded-2xl border border-neutral shadow-2xl">
        </div>
        @endif
    </div>
</section>
