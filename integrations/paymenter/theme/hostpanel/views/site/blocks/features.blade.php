@php($cols = ['2' => 'md:grid-cols-2', '3' => 'md:grid-cols-2 lg:grid-cols-3', '4' => 'md:grid-cols-2 lg:grid-cols-4'][$d['columns'] ?? '3'] ?? 'md:grid-cols-2 lg:grid-cols-3')
<section class="hp-section border-y border-neutral bg-background-secondary">
    <div class="container">
        @if (!empty($d['title']) || !empty($d['subtitle']))
        <div class="mx-auto mb-12 max-w-2xl text-center">
            @if (!empty($d['title']))<h2 class="hp-h2">{{ $d['title'] }}</h2>@endif
            @if (!empty($d['subtitle']))<p class="hp-lead">{{ $d['subtitle'] }}</p>@endif
        </div>
        @endif
        <div class="grid gap-5 {{ $cols }}">
            @foreach (($d['items'] ?? []) as $it)
            <div class="hp-card p-6 transition hover:border-primary/40">
                <div class="flex size-12 items-center justify-center rounded-xl bg-primary/10 text-primary">
                    <x-dynamic-component :component="'ri-' . preg_replace('/[^a-z0-9-]/', '', $it['icon'] ?? 'star-line')" class="size-6" />
                </div>
                <h3 class="mt-4 text-lg font-bold">{{ $it['title'] ?? '' }}</h3>
                @if (!empty($it['text']))<p class="mt-2 text-sm leading-relaxed text-base/65">{{ $it['text'] }}</p>@endif
            </div>
            @endforeach
        </div>
    </div>
</section>
