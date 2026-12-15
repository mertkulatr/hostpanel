<div>
    <section class="hp-hero-gradient border-b border-neutral">
        <div class="container py-14 text-center">
            <h1 class="text-4xl font-extrabold tracking-tight md:text-5xl">{{ $category->name }}</h1>
            @if ($category->description)
            <article class="hp-prose prose mx-auto mt-4 max-w-2xl text-lg dark:prose-invert">{!! $category->description !!}</article>
            @endif
            @if ($categories->count() > 1)
            <div class="mt-8 inline-flex flex-wrap justify-center gap-2 rounded-2xl border border-neutral bg-background p-1.5">
                @foreach ($categories as $ccategory)
                <a href="{{ route('category.show', ['category' => $ccategory->slug]) }}" wire:navigate
                    class="rounded-xl px-4 py-2 text-sm font-semibold transition {{ $category->id == $ccategory->id ? 'bg-primary text-white shadow' : 'text-base/70 hover:text-primary' }}">{{ $ccategory->name }}</a>
                @endforeach
            </div>
            @endif
        </div>
    </section>
    @if (!count($products))
    {{-- Ürün varsa şerit ürün bloğunun içinde zaten çıkıyor; burada yalnızca alt kategori sayfaları için --}}
    <div class="container mt-8"><x-kur-seridi /></div>
    @endif

    @if (count($childCategories) >= 1)
    <div class="container mt-12 grid gap-5 sm:grid-cols-2 lg:grid-cols-3">
        @foreach ($childCategories as $childCategory)
        <a href="{{ route('category.show', ['category' => $childCategory->slug]) }}" wire:navigate class="hp-card p-6 transition hover:border-primary/40 hover:shadow-md">
            @if ($childCategory->image)<img src="{{ Storage::url($childCategory->image) }}" alt="{{ $childCategory->name }}" loading="lazy" decoding="async" class="mb-4 h-32 w-full rounded-lg object-cover">@endif
            <h2 class="text-xl font-bold">{{ $childCategory->name }}</h2>
            @if(theme('show_category_description', true))<article class="prose prose-sm mt-2 dark:prose-invert">{!! $childCategory->description !!}</article>@endif
            <span class="mt-4 inline-flex items-center gap-1 text-sm font-semibold text-primary">{{ __('common.button.view') }} <x-ri-arrow-right-line class="size-4" /></span>
        </a>
        @endforeach
    </div>
    @endif

    @if (count($products))
    @include('site.blocks.products', ['d' => ['category_id' => $category->id, 'button' => 'Hemen al', 'highlight' => null], 'compact' => false])
    @endif
</div>
