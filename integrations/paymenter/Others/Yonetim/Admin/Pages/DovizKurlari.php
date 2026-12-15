<?php

namespace Paymenter\Extensions\Others\Yonetim\Admin\Pages;

use App\Models\Setting;
use App\Providers\SettingsProvider;
use Filament\Actions\Action;
use Filament\Forms\Components\TextInput;
use Filament\Forms\Components\Toggle;
use Filament\Forms\Concerns\InteractsWithForms;
use Filament\Forms\Contracts\HasForms;
use Filament\Notifications\Notification;
use Filament\Pages\Page;
use Filament\Schemas\Components\Actions;
use Filament\Schemas\Components\Form;
use Filament\Schemas\Components\Section;
use Filament\Schemas\Schema;
use Illuminate\Support\Facades\Auth;
use Paymenter\Extensions\Others\Yonetim\Kur;

/** Döviz kurları: TCMB kurlarıyla USD/EUR fiyatlarının otomatik üretilmesi ve ana sayfadaki kur şeridi. */
class DovizKurlari extends Page implements HasForms
{
    use InteractsWithForms;

    protected string $view = 'yonetim::doviz-kurlari';

    protected static ?string $slug = 'doviz-kurlari';

    protected static ?string $title = 'Döviz kurları';

    protected static ?string $navigationLabel = 'Döviz kurları';

    protected static string|\BackedEnum|null $navigationIcon = 'ri-exchange-dollar-line';

    protected static string|\UnitEnum|null $navigationGroup = 'Configuration';

    protected static ?int $navigationSort = 7;

    public ?array $data = [];

    public static function canAccess(): bool
    {
        return (bool) Auth::user()?->hasPermission('admin.settings.view');
    }

    private static function yazabilir(): bool
    {
        return (bool) Auth::user()?->hasPermission('admin.settings.update');
    }

    public function mount(): void
    {
        $d = Kur::durum();
        $this->form->fill(['kur_aktif' => $d['aktif'], 'kur_serit' => $d['serit'], 'kur_marj' => $d['marj']]);
    }

    public function form(Schema $schema): Schema
    {
        $yaz = self::yazabilir();

        return $schema->components([
            Form::make([
                Section::make('Ayarlar')->columns(3)->schema([
                    Toggle::make('kur_aktif')->label('USD ve EUR fiyatlarını TL fiyatlardan otomatik üret')->inline(false)->disabled(!$yaz)
                        ->helperText('Her gün TCMB kuru açıklandıktan sonra (15:45) tüm paket ve seçenek fiyatları yeniden hesaplanır. Elle girilen USD/EUR fiyatlarının üzerine yazılır.'),
                    Toggle::make('kur_serit')->label('Ana sayfada kur şeridini göster')->inline(false)->disabled(!$yaz),
                    TextInput::make('kur_marj')->label('Kur farkı payı (%)')->numeric()->minValue(-20)->maxValue(50)->suffix('%')->disabled(!$yaz)
                        ->helperText('Dövizle ödemede kur riskine karşı fiyata eklenir. 0 = TCMB kuru.'),
                ]),
            ])->livewireSubmitHandler('kaydet')
                ->footer([Actions::make([Action::make('kaydet')->label('Kaydet ve fiyatları güncelle')->submit('kaydet')->visible($yaz)])]),
        ])->statePath('data');
    }

    public function kaydet(): void
    {
        abort_unless(self::yazabilir(), 403);
        $d = $this->form->getState();
        foreach (['kur_aktif' => $d['kur_aktif'] ? '1' : '0', 'kur_serit' => $d['kur_serit'] ? '1' : '0', 'kur_marj' => (string) (float) ($d['kur_marj'] ?? 0)] as $k => $v) {
            Setting::updateOrCreate(['key' => $k, 'settingable_type' => null, 'settingable_id' => null], ['value' => $v, 'type' => 'string']);
        }
        SettingsProvider::flushCache();
        $this->guncelle(false);
    }

    protected function getHeaderActions(): array
    {
        return [
            Action::make('simdi')->label('Kurları şimdi güncelle')->icon('ri-refresh-line')->visible(self::yazabilir())
                ->action(fn () => $this->guncelle(true)),
        ];
    }

    public function guncelle(bool $kurCek): void
    {
        abort_unless(self::yazabilir(), 403);
        try {
            $r = Kur::guncelle($kurCek);
            $d = Kur::durum();
            Notification::make()->title('Kurlar güncellendi')
                ->body('1 USD = ' . number_format($r['kurlar']['USD'], 4, ',', '.') . ' ₺, 1 EUR = ' . number_format($r['kurlar']['EUR'], 4, ',', '.') . ' ₺. '
                    . ($d['aktif'] ? $r['fiyat'] . ' fiyat güncellendi.' : 'Otomatik fiyat kapalı.')
                    . ($d['hata'] ? ' Uyarı: ' . $d['hata'] : ''))
                ->color($d['hata'] ? 'warning' : 'success')->send();
        } catch (\Throwable $e) {
            Notification::make()->title('Kurlar alınamadı')->body($e->getMessage())->danger()->send();
        }
    }
}
