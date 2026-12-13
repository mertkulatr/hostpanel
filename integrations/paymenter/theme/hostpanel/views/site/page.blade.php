<div>
    @if (!$page->is_published)
    <div class="bg-warning/15 py-2 text-center text-sm font-medium text-warning">Bu sayfa yayında değil; yalnızca yöneticiler görebilir.</div>
    @endif
    @if (empty($page->blocks))
    <div class="container hp-section"><h1 class="hp-h2">{{ $page->title }}</h1></div>
    @else
    @include('site.blocks', ['blocks' => $page->blocks])
    @endif
</div>
