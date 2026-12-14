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

        // Destek ekleri: güvenli türler + ekranda önizleme (Destek.php)
        Destek::kaydet();
        Gate::policy(\App\Models\TicketMessageAttachment::class, EkPolitikasi::class);
        Route::middleware(['web', 'auth'])->group(function () {
            Route::get('/destek/ek/{attachment:uuid}', [Destek::class, 'goster'])
                ->name('yonetim.ek')->middleware('can:view,attachment');
        });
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
