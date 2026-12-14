<?php

namespace Paymenter\Extensions\Others\Yonetim;

use App\Attributes\ExtensionMeta;
use App\Classes\Extension\Extension;
use Filament\Support\Facades\FilamentView;
use Filament\View\PanelsRenderHook;
use Illuminate\Contracts\Http\Kernel;
use Illuminate\Support\Facades\Route;
use Illuminate\Support\Facades\View;
use Illuminate\Support\HtmlString;
use Livewire\Livewire;
use Paymenter\Extensions\Others\Yonetim\Livewire\Login;

/**
 * Yönetim paneli Türkçeleştirme + yöneticiye özel giriş sayfası (/yonetim).
 * Paymenter'ın kaynak koduna dokunmaz: yönetim sayfalarının yanıtındaki sabit İngilizce metinler
 * dict.php sözlüğüyle Türkçeye çevrilir; /admin'e oturumsuz gelen yönetici /yonetim girişine yönlenir.
 */
#[ExtensionMeta(
    name: 'Türkçe yönetim',
    description: 'Yönetim panelini Türkçeleştirir ve yöneticilere özel giriş sayfası ekler.',
    version: '1.0.0',
    author: 'Hostpanel',
)]
class Yonetim extends Extension
{
    public function getConfig($values = [])
    {
        return [[
            'name' => 'Notice',
            'type' => 'placeholder',
            'label' => new HtmlString('Yönetici girişi: <a class="text-primary-600" href="' . url('/yonetim') . '">' . url('/yonetim') . '</a>. Çeviriler <code>extensions/Others/Yonetim/dict.php</code> dosyasındadır.'),
        ]];
    }

    public function boot()
    {
        View::addNamespace('yonetim', __DIR__ . '/resources/views');
        // Türkçe fatura PDF'i (resources/override/pdf/invoice.blade.php) çekirdeğin görünümünün önüne geçer
        View::prependLocation(__DIR__ . '/resources/override');
        FilamentView::registerRenderHook(PanelsRenderHook::HEAD_END, fn () => view('yonetim::admin-style')->render());
        Livewire::component('yonetim.login', Login::class);
        Route::middleware('web')->group(function () {
            Route::get('/yonetim', Login::class)->name('yonetim.login');
        });
        app(Kernel::class)->pushMiddleware(Translate::class);
    }
}
