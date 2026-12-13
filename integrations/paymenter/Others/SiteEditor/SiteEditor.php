<?php

namespace Paymenter\Extensions\Others\SiteEditor;

use App\Attributes\ExtensionMeta;
use App\Classes\Extension\Extension;
use App\Helpers\ExtensionHelper;
use Exception;
use Illuminate\Support\Facades\Event;
use Illuminate\Support\Facades\View;
use Illuminate\Support\HtmlString;
use Livewire\Livewire;
use Paymenter\Extensions\Others\SiteEditor\Admin\Resources\PageResource;
use Paymenter\Extensions\Others\SiteEditor\Livewire\Show;
use Paymenter\Extensions\Others\SiteEditor\Models\Page;

/**
 * Site düzenleyici: satış sayfası, müşteri paneli girişi ve serbest sayfalar blok blok yönetim panelinden düzenlenir
 * (kahraman alanı, ürün/fiyat kartları, özellikler, SSS, metin, çağrı, duyuru, hızlı bağlantılar, özel HTML).
 * Bloklar "Hostpanel" temasındaki site/blocks/*.blade.php görünümleriyle çizilir.
 */
#[ExtensionMeta(
    name: 'Site düzenleyici',
    description: 'Satış sayfasını, müşteri panelini ve sayfaları kod yazmadan blok blok düzenleyin.',
    version: '1.0.0',
    author: 'Hostpanel',
)]
class SiteEditor extends Extension
{
    public function getConfig($values = [])
    {
        try {
            $link = PageResource::getUrl();
        } catch (Exception) {
            $link = null;
        }

        return [[
            'name' => 'Notice',
            'type' => 'placeholder',
            'label' => new HtmlString($link
                ? 'Sayfaları düzenlemek için <a class="text-primary-600" href="' . $link . '">Site düzenleyici &gt; Sayfalar</a> bölümüne gidin. Renkler, üst duyuru çubuğu, iletişim ve sosyal medya bilgileri Ayarlar &gt; Tema bölümündedir.'
                : 'Eklentiyi etkinleştirin, ardından Site düzenleyici > Sayfalar bölümünden sayfaları düzenleyin.'),
        ]];
    }

    public function installed()
    {
        ExtensionHelper::runMigrations('extensions/Others/SiteEditor/database/migrations');
    }

    public function enabled($extension = null)
    {
        $this->installed();
    }

    public function uninstalled()
    {
        ExtensionHelper::rollbackMigrations('extensions/Others/SiteEditor/database/migrations');
    }

    public function boot()
    {
        require __DIR__ . '/routes.php';
        View::addNamespace('siteeditor', __DIR__ . '/resources/views');
        Livewire::component('siteeditor.show', Show::class);

        Event::listen('permissions', fn () => [
            'admin.site_pages.view' => 'View Site Pages',
            'admin.site_pages.update' => 'Edit Site Pages',
        ]);

        Event::listen('navigation', function () {
            return Page::links('show_in_nav')->map(fn ($p) => [
                'name' => $p->title,
                'url' => route('site.page', $p->slug),
                'priority' => 50,
            ])->values()->all();
        });
    }
}
