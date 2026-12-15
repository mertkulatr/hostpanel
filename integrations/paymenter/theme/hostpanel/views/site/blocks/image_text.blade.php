@php($img = !empty($d['image']) ? Storage::disk('public')->url($d['image']) : null)
<section class="hp-section bg-background">
    <div class="container grid items-center gap-12 lg:grid-cols-2">
        <div class="{{ ($d['side'] ?? 'right') === 'left' ? 'lg:order-2' : '' }}">
            @if (!empty($d['title']))<h2 class="hp-h2">{{ $d['title'] }}</h2>@endif
            <article class="hp-prose prose mt-5 max-w-none dark:prose-invert">{!! $d['content'] ?? '' !!}</article>
            @if (!empty($d['button_text']))
            <a href="{{ $d['button_url'] ?? '#' }}" class="hp-btn-primary mt-7">{{ $d['button_text'] }} <x-ri-arrow-right-line class="size-5" /></a>
            @endif
        </div>
        @if ($img)
        <img src="{{ $img }}" alt="{{ $d['title'] ?? '' }}" loading="lazy" decoding="async" class="w-full rounded-2xl border border-neutral shadow-xl {{ ($d['side'] ?? 'right') === 'left' ? 'lg:order-1' : '' }}">
        @endif
    </div>
</section>
