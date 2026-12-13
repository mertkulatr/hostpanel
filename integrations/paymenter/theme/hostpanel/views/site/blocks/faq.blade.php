<section class="hp-section bg-background">
    <div class="container max-w-3xl">
        @if (!empty($d['title']))<h2 class="hp-h2 mb-10 text-center">{{ $d['title'] }}</h2>@endif
        <div class="space-y-3">
            @foreach (($d['items'] ?? []) as $it)
            <details class="hp-faq hp-card group px-6 py-5">
                <summary class="flex cursor-pointer items-center justify-between gap-4 font-semibold">
                    {{ $it['q'] ?? '' }}
                    <x-ri-add-line class="hp-faq-icon size-5 shrink-0 text-primary transition-transform" />
                </summary>
                <div class="mt-3 text-sm leading-relaxed text-base/70">{!! nl2br(e($it['a'] ?? '')) !!}</div>
            </details>
            @endforeach
        </div>
    </div>
</section>
