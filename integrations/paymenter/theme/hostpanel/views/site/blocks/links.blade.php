<section class="{{ $compact ? 'mb-8' : 'container my-10' }}">
    @if (!empty($d['title']))<h2 class="mb-4 text-lg font-bold">{{ $d['title'] }}</h2>@endif
    <div class="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
        @foreach (($d['items'] ?? []) as $it)
        <a href="{{ $it['url'] ?? '#' }}" class="hp-card group flex items-center gap-4 p-5 transition hover:border-primary/40 hover:shadow-md">
            <div class="flex size-11 shrink-0 items-center justify-center rounded-xl bg-primary/10 text-primary">
                <x-dynamic-component :component="'ri-' . preg_replace('/[^a-z0-9-]/', '', $it['icon'] ?? 'star-line')" class="size-6" />
            </div>
            <div class="min-w-0 flex-1">
                <div class="font-semibold group-hover:text-primary">{{ $it['title'] ?? '' }}</div>
                @if (!empty($it['text']))<div class="truncate text-sm text-base/60">{{ $it['text'] }}</div>@endif
            </div>
            <x-ri-arrow-right-s-line class="size-5 text-base/40 group-hover:text-primary" />
        </a>
        @endforeach
    </div>
</section>
