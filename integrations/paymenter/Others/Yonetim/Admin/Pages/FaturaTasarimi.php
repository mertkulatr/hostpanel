<?php

namespace Paymenter\Extensions\Others\Yonetim\Admin\Pages;

use App\Models\Invoice;
use App\Models\Setting;
use App\Providers\SettingsProvider;
use Filament\Actions\Action;
use Filament\Forms\Components\ColorPicker;
use Filament\Forms\Components\FileUpload;
use Filament\Forms\Components\TextInput;
use Filament\Forms\Components\Textarea;
use Filament\Forms\Components\Toggle;
use Filament\Forms\Concerns\InteractsWithForms;
use Filament\Forms\Contracts\HasForms;
use Filament\Notifications\Notification;
use Filament\Pages\Page;
use Filament\Schemas\Components\Actions;
use Filament\Schemas\Components\Form;
use Filament\Schemas\Components\Grid;
use Filament\Schemas\Components\Section;
use Filament\Schemas\Schema;
use Illuminate\Support\Facades\Auth;
use Paymenter\Extensions\Others\Yonetim\Fatura;

/**
 * Fatura tasarımı: logo, renkler, hizmeti sağlayan bilgileri, ödeme koşulları, alt not ve imza.
 * PDF ve müşteri panelindeki fatura bu ayarlarla çizilir; sağda son faturayla canlı önizleme.
 */
class FaturaTasarimi extends Page implements HasForms
{
    use InteractsWithForms;

    protected string $view = 'yonetim::fatura-tasarimi';

    protected static ?string $slug = 'fatura-tasarimi';

    protected static ?string $title = 'Fatura tasarımı';

    protected static ?string $navigationLabel = 'Fatura tasarımı';

    protected static string|\BackedEnum|null $navigationIcon = 'ri-file-paper-2-line';

    protected static string|\UnitEnum|null $navigationGroup = 'Configuration';

    protected static ?int $navigationSort = 6;

    public ?array $data = [];

    public int $surum = 0;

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
        $d = [];
        foreach (array_keys(Fatura::ALANLAR) as $k) {
            $d[$k] = config('settings.' . $k);
        }
        $a = Fatura::ayarlar();
        $d['fatura_renk'] = $a['fatura_renk'];
        $d['fatura_vurgu'] = $a['fatura_vurgu'];
        $d['fatura_proforma_baslik'] = $a['fatura_proforma_baslik'];
        $d['fatura_baslik'] = $a['fatura_baslik'];
        $d['fatura_proforma_not'] = $a['fatura_proforma_not'];
        $d['fatura_damga'] = (bool) $a['fatura_damga'];
        $this->form->fill($d);
    }

    public function form(Schema $schema): Schema
    {
        $yaz = self::yazabilir();
        $gorsel = fn (string $ad, string $etiket, string $yardim) => FileUpload::make($ad)->label($etiket)->helperText($yardim)
            ->image()->disk('public')->directory('fatura')->visibility('public')->maxSize(2048)->disabled(!$yaz);

        return $schema->components([
            Form::make([
                Section::make('Görünüm')->columns(2)->schema([
                    $gorsel('fatura_logo', 'Logo', 'Boş bırakılırsa sitenin logosu, o da yoksa aşağıdaki marka adı yazılır. PNG/JPG, en fazla 2 MB.'),
                    $gorsel('fatura_imza', 'İmza / kaşe görseli', 'Belgenin sağ altında görünür. Arka planı şeffaf PNG önerilir.'),
                    TextInput::make('fatura_marka')->label('Marka adı (logo yoksa)')->placeholder((string) config('settings.company_name'))->maxLength(60)->disabled(!$yaz),
                    TextInput::make('fatura_slogan')->label('Logo altı yazı')->placeholder('Ör. Web Hosting ve E-posta Hizmetleri')->maxLength(80)->disabled(!$yaz),
                    ColorPicker::make('fatura_renk')->label('Ana renk (başlıklar)')->disabled(!$yaz),
                    ColorPicker::make('fatura_vurgu')->label('Vurgu rengi (tablo başlık çizgisi)')->disabled(!$yaz),
                    TextInput::make('fatura_imza_ad')->label('İmza altındaki ad')->maxLength(60)->disabled(!$yaz),
                    Toggle::make('fatura_damga')->label('Sağ üst köşede durum şeridi (ÖDENDİ / ÖDENMEDİ / İPTAL)')->disabled(!$yaz)->inline(false),
                ]),
                Section::make('Bilgiler')->columns(2)->schema([
                    Textarea::make('fatura_saglayan')->label('Hizmeti sağlayan')->rows(7)->disabled(!$yaz)
                        ->placeholder("Firma Adı\nAdres\nTelefon\nE-posta: ...\nVergi Dairesi: ...\nVergi No: ...")
                        ->helperText('Her satır ayrı yazılır, ilk satır kalın. Boşsa Ayarlar > Fatura\'daki "Fatura adresi" kullanılır.'),
                    Textarea::make('fatura_odeme')->label('Banka / ödeme bilgileri')->rows(7)->disabled(!$yaz)
                        ->placeholder("Ödeme Şekli: Havale/EFT\nBanka: ...\nIBAN: TR..")
                        ->helperText('Ödenmemiş faturalarda "Ödeme Yapabileceğiniz Banka Bilgileri" başlığıyla, Fatura Sahibi\'nin yanında görünür. Boşsa bölüm gösterilmez.'),
                    Grid::make(2)->columnSpanFull()->schema([
                        TextInput::make('fatura_proforma_baslik')->label('Proforma belge başlığı')->required()->maxLength(40)->disabled(!$yaz),
                        TextInput::make('fatura_baslik')->label('Fatura belge başlığı')->required()->maxLength(40)->disabled(!$yaz),
                    ]),
                    Textarea::make('fatura_proforma_not')->label('Proforma alt notu')->rows(3)->maxLength(500)->disabled(!$yaz),
                    Textarea::make('fatura_not')->label('Fatura alt notu')->rows(3)->maxLength(500)->disabled(!$yaz),
                ]),
            ])->livewireSubmitHandler('kaydet')
                ->footer([Actions::make([Action::make('kaydet')->label('Kaydet')->submit('kaydet')->visible($yaz)])]),
        ])->statePath('data');
    }

    public function kaydet(): void
    {
        abort_unless(self::yazabilir(), 403);
        $d = $this->form->getState();
        foreach (array_keys(Fatura::ALANLAR) as $k) {
            $v = $d[$k] ?? null;
            if (is_array($v)) {
                $v = array_values($v)[0] ?? null;
            }
            if (is_bool($v)) {
                $v = $v ? '1' : '0';
            }
            Setting::updateOrCreate(['key' => $k, 'settingable_type' => null, 'settingable_id' => null],
                ['value' => $v === null ? '' : (string) $v, 'type' => 'string']);
        }
        SettingsProvider::flushCache();
        $this->surum++;
        Notification::make()->title('Fatura tasarımı kaydedildi')->success()->send();
    }

    public static function ornekFatura(): ?Invoice
    {
        return Invoice::with(['items', 'user'])->whereHas('items')->latest('id')->first();
    }
}
