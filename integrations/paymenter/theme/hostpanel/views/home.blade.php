@php($hpPage = class_exists(\Paymenter\Extensions\Others\SiteEditor\Models\Page::class) ? \Paymenter\Extensions\Others\SiteEditor\Models\Page::forKind('home') : null)
<div>
    @if ($hpPage && !empty($hpPage->blocks))
        @unless (collect($hpPage->blocks)->contains(fn ($b) => ($b['type'] ?? '') === 'hero'))
        <h1 class="sr-only">{{ config('app.name') }} – {{ $hpPage->title }}</h1>
        @endunless
        @include('site.blocks', ['blocks' => $hpPage->blocks])
    @else
        @include('site.blocks', ['blocks' => [
            ['type' => 'hero', 'data' => ['title' => config('app.name'), 'subtitle' => strip_tags(theme('home_page_text', '')), 'style' => 'gradient', 'primary_text' => 'Paketleri incele', 'primary_url' => '#paketler']],
            ['type' => 'products', 'data' => ['anchor' => 'paketler', 'title' => __('services.services')]],
        ]])
    @endif
    {!! hook('pages.home') !!}
</div>
