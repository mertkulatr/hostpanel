@if (!empty($d['items']))
<section class="border-b border-neutral bg-background">
    <div class="container grid grid-cols-2 gap-6 py-10 md:grid-cols-4">
        @foreach ($d['items'] as $it)
        <div class="text-center">
            <div class="text-3xl font-extrabold tracking-tight text-primary md:text-4xl">{{ $it['value'] ?? '' }}</div>
            <div class="mt-1 text-sm font-medium text-base/60">{{ $it['label'] ?? '' }}</div>
        </div>
        @endforeach
    </div>
</section>
@endif
