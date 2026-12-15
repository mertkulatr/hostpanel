<div>
    @if (!$page->is_published)
    <div class="bg-warning/15 py-2 text-center text-sm font-medium text-warning">Bu sayfa yayında değil; yalnızca yöneticiler görebilir.</div>
    @endif
    @if (empty($page->blocks))
    <div class="container hp-section"><h1 class="hp-h2">{{ $page->title }}</h1></div>
    @else
    @unless (collect($page->blocks)->contains(fn ($b) => ($b['type'] ?? '') === 'hero'))
    {{-- kahraman bloğu yoksa sayfanın tek h1 başlığı --}}
    <div class="container pt-10 md:pt-14"><h1 class="text-3xl font-extrabold tracking-tight md:text-4xl">{{ $page->title }}</h1></div>
    @endunless
    @include('site.blocks', ['blocks' => $page->blocks])
    @endif
</div>
