<section class="{{ $compact ? 'mb-8' : 'hp-section' }}">
    <div class="{{ $compact ? '' : 'container' }}">
        <div class="hp-hero-dark relative overflow-hidden rounded-3xl px-8 py-14 text-center text-white md:px-16">
            <h2 class="text-3xl font-extrabold tracking-tight md:text-4xl">{{ $d['title'] ?? '' }}</h2>
            @if (!empty($d['text']))<p class="mx-auto mt-4 max-w-2xl text-lg text-white/75">{{ $d['text'] }}</p>@endif
            @if (!empty($d['button_text']))
            <a href="{{ $d['button_url'] ?? '#' }}" class="hp-btn mt-8 bg-white px-6 py-3.5 text-base text-gray-900 shadow-lg hover:bg-white/90">{{ $d['button_text'] }} <x-ri-arrow-right-line class="size-5" /></a>
            @endif
        </div>
    </div>
</section>
