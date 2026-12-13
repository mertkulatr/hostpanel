<section class="{{ $compact ? 'mb-8' : 'hp-section' }} bg-background">
    <div class="{{ $compact ? '' : 'container' }}">
        <div class="mx-auto {{ $compact ? '' : 'max-w-3xl' }}">
            @if (!empty($d['title']))<h2 class="hp-h2 mb-6">{{ $d['title'] }}</h2>@endif
            <article class="hp-prose prose max-w-none dark:prose-invert">{!! $d['content'] ?? '' !!}</article>
        </div>
    </div>
</section>
