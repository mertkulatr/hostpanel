<?php

namespace Paymenter\Extensions\Others\SiteEditor\Livewire;

use Livewire\Component;
use Paymenter\Extensions\Others\SiteEditor\Models\Page;

class Show extends Component
{
    public Page $page;

    public function mount(string $slug)
    {
        $page = Page::where('slug', $slug)->where('kind', 'page')->first();
        abort_if(!$page || (!$page->is_published && !auth()->user()?->hasPermission('admin.site_pages.view')), 404);
        $this->page = $page;
    }

    public function render()
    {
        return view()->exists('site.page') ? view('site.page')->title($this->page->title) : view('siteeditor::page')->title($this->page->title);
    }
}
