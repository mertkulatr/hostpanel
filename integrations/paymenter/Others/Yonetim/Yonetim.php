<?php

namespace Paymenter\Extensions\Others\Yonetim;

use App\Attributes\ExtensionMeta;
use App\Classes\Extension\Extension;
use App\Admin\Resources\UserResource\Pages\ListUsers;
use Filament\Forms\Components\FileUpload;
use Filament\Support\Facades\FilamentView;
use Filament\Tables\Table;
use Filament\View\PanelsRenderHook;
use Illuminate\Contracts\Http\Kernel;
use Illuminate\Support\Facades\Gate;
use Illuminate\Support\Facades\Route;
use Illuminate\Support\Facades\View;
use Illuminate\Support\HtmlString;
use Livewire\Livewire;
use Paymenter\Extensions\Others\Yonetim\Livewire\Login;

/**
 * Yönetim paneli Türkçeleştirme + yöneticiye özel giriş sayfası (/yonetim), destek eki önizleme/denetimi,
 * Müşteriler (rolsüz) / Kullanıcılar (personel) ayrımı.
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
    private function app_booted(callable $f): void
    {
        app()->booted($f);
    }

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
        // Döviz kurları: TCMB kuru açıklandıktan sonra USD/EUR fiyatları TL fiyatlardan yeniden üretilir (Kur.php)
        if (app()->runningInConsole()) {
            $this->app_booted(function () {
                $s = app(\Illuminate\Console\Scheduling\Schedule::class);
                foreach (['09:05', '15:45'] as $saat) {
                    $s->call(fn () => Kur::guncelle(true))->name('yonetim-kur-' . $saat)->dailyAt($saat)->onOneServer();
                }
            });
        }

        // Destek ekleri: güvenli türler + ekranda önizleme (Destek.php)
        Destek::kaydet();
        // Demo modu: yeni üyelik ve sipariş kapalı (Demo.php)
        Demo::kaydet();
        // Sipariş sayfası: promosyon kodu, sepete ekle / hemen al (Siparis.php)
        Siparis::kaydet();
        // Adres / vergi bilgisi değişince ödenmemiş faturalar güncellenir (Fatura.php)
        Fatura::kaydet();
        Seo::kaydet();
        Gate::policy(\App\Models\TicketMessageAttachment::class, EkPolitikasi::class);
        Route::middleware(['web', 'auth'])->group(function () {
            Route::get('/destek/ek/{attachment:uuid}', [Destek::class, 'goster'])
                ->name('yonetim.ek')->middleware('can:view,attachment');
        });
        // Kur şeridindeki TL / USD / EUR düğmeleri (çekirdeğin para birimi seçicisiyle aynı kurallar: sepet doluysa değişmez)
        Route::middleware('web')->get('/para-birimi/{kod}', function (string $kod) {
            $kod = strtoupper($kod);
            abort_unless(\App\Models\Currency::where('code', $kod)->exists(), 404);
            if (\App\Classes\Cart::items()->count() > 0 && session('currency') !== $kod) {
                return back()->with('notification', ['message' => __('account.currency_locked_by_cart'), 'type' => 'error']);
            }
            session(['currency' => $kod]);
            $cart = \App\Classes\Cart::get();
            if ($cart->exists) {
                $cart->currency_code = $kod;
                $cart->save();
            }
            $geri = url()->previous();

            return redirect(str_starts_with($geri, url('/')) ? $geri : url('/'));
        })->name('yonetim.para-birimi');
        // Yönetim > Fatura tasarımı önizlemesi (kaydedilen ayarlarla, seçilen faturayla)
        Route::middleware(['web', 'auth'])->get('/admin/fatura-onizleme/{invoice}', function (\App\Models\Invoice $invoice) {
            abort_unless((bool) auth()->user()?->hasPermission('admin.settings.view'), 403);
            if (request()->boolean('pdf')) {
                return \App\Classes\PDF::generateInvoice($invoice)->stream('onizleme.pdf');
            }

            return response('<!doctype html><html lang="tr"><head><meta charset="utf-8"><title>Önizleme</title></head>'
                . '<body style="margin:0;background:#fff"><div style="padding:40px 44px">'
                . view('yonetim::fatura-belge', ['invoice' => $invoice, 'ortam' => 'web'])->render() . '</div></body></html>');
        })->name('yonetim.fatura-onizleme');
        // Yönetimdeki talep yanıtı ekleri de aynı izin listesiyle sınırlanır
        FileUpload::configureUsing(function (FileUpload $c) {
            if ($c->getName() === 'attachments') {
                $c->acceptedFileTypes(array_values(array_unique(array_diff(array_merge(...array_values(Destek::TURLER)), ["application/zip"]))))
                    ->maxSize(Destek::MAKS_KB)->maxFiles(Destek::MAKS_ADET)
                    ->helperText('İzin verilen türler: ' . Destek::kabulMetni() . '. Dosya başına en fazla 10 MB.');
            }
        });
        // "Müşteriler" (çekirdeğin Users listesi) yalnızca rolü olmayan hesapları gösterir; personel "Kullanıcılar"da
        Table::configureUsing(function (Table $table) {
            $lw = $table->getLivewire();
            if ($lw instanceof ListUsers) {
                $table->modifyQueryUsing(fn ($query) => $query->whereNull('role_id'));
            }
            // Hizmet düzenleme sayfasındaki "Özellikler" ve "Seçenekler" tablolarının ne işe yaradığı
            if ($lw instanceof \App\Admin\Resources\Common\RelationManagers\PropertiesRelationManager
                && $lw->getOwnerRecord() instanceof \App\Models\Service) {
                $table->description('Hizmete bağlı teknik bilgiler (anahtar = değer). Sunucu eklentisi hizmeti açarken bunları yazar '
                    . '(ör. hostpanel_username = Hostpanel kullanıcı adı, domain = alan adı) ve askıya alma, paket değiştirme, panele giriş gibi '
                    . 'işlemlerde buradan okur. Değiştirmek hizmetin sunucudaki hesapla bağını koparabilir; emin değilseniz dokunmayın.');
            }
            if ($lw instanceof \App\Admin\Resources\ServiceResource\RelationManagers\ConfigOptionsRelationManager) {
                $table->description('Müşterinin sipariş sırasında seçtiği yapılandırma seçenekleri (ör. ek disk, PHP sürümü). Hizmet fiyatını ve '
                    . 'sunucuya gönderilen paket değerlerini belirler; aynı adlı ürün ayarının önüne geçer. Değiştirdikten sonra sunucuya uygulamak için '
                    . '"Eklenti işlemini tetikle > Paketi sunucuya uygula" kullanın, fiyat için "Fiyatı yeniden hesapla"ya basın.');
            }
        });
    }
}
