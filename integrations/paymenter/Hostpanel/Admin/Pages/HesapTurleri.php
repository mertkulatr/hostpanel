<?php

namespace Paymenter\Extensions\Servers\Hostpanel\Admin\Pages;

use App\Models\Product;
use App\Models\Setting;
use Filament\Actions\Action;
use Filament\Forms\Components\CheckboxList;
use Filament\Forms\Components\Repeater;
use Filament\Forms\Components\Select;
use Filament\Forms\Components\TextInput;
use Filament\Forms\Concerns\InteractsWithForms;
use Filament\Forms\Contracts\HasForms;
use Filament\Notifications\Notification;
use Filament\Pages\Page;
use Filament\Schemas\Components\Actions;
use Filament\Schemas\Components\Form;
use Filament\Schemas\Components\Section;
use Filament\Schemas\Schema;
use Illuminate\Support\Facades\Auth;
use Illuminate\Support\Facades\DB;
use Paymenter\Extensions\Servers\Hostpanel\Hostpanel;

/**
 * Hostpanel hesap türleri: Müşteri/Bayi × web / e-posta / ikisi. Ürünün "Hesap türü" seçeneği buradan gelir.
 * Ayrıca Hostpanel paketleri arasında yükseltme/düşürme geçişlerini tek tıkla açar.
 */
class HesapTurleri extends Page implements HasForms
{
    use InteractsWithForms;

    protected string $view = 'hostpanel::hesap-turleri';

    protected static ?string $slug = 'hesap-turleri';

    protected static ?string $title = 'Hesap türleri ve paket geçişleri';

    protected static ?string $navigationLabel = 'Hesap türleri';

    protected static string|\BackedEnum|null $navigationIcon = 'ri-folder-user-line';

    protected static string|\UnitEnum|null $navigationGroup = 'Configuration';

    protected static ?int $navigationSort = 5;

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
        $this->form->fill(['turler' => Hostpanel::turler()]);
    }

    /** Ürünlerde kullanılan tür anahtarları => ürün adları */
    public static function kullanilanlar(): array
    {
        $out = [];
        $rows = Setting::where('settingable_type', Product::class)->where('key', 'role')->get(['settingable_id', 'value']);
        $adlar = Product::whereIn('id', $rows->pluck('settingable_id'))->pluck('name', 'id');
        foreach ($rows as $r) {
            $out[(string) $r->value][] = $adlar[$r->settingable_id] ?? ('#' . $r->settingable_id);
        }

        return $out;
    }

    /** Hostpanel sunucusuna bağlı ürünler */
    public static function paketler()
    {
        return Product::whereHas('server', fn ($q) => $q->where('extension', 'Hostpanel'))->with(['upgrades', 'plans'])->orderBy('name')->get();
    }

    public function form(Schema $schema): Schema
    {
        $kullanilan = self::kullanilanlar();

        return $schema->components([
            Form::make([
                Section::make('Hesap türleri')
                    ->description('Ürün oluştururken Sunucu > Hesap türü listesinde görünür. Müşteri yalnızca kendi sitelerini/e-postalarını yönetir; Bayi kendi müşterilerini açabilir. '
                        . '"Yalnızca web" türünde e-posta alan adı, "yalnızca e-posta" türünde site açılamaz. Bir ürünün kullandığı türün kodu değiştirilemez ve silinemez.')
                    ->schema([
                        Repeater::make('turler')->hiddenLabel()
                            ->addActionLabel('Yeni hesap türü ekle')
                            ->itemLabel(fn (array $state) => ($state['label'] ?? '') . (isset($kullanilan[$state['key'] ?? '']) ? '  ·  kullanan ürünler: ' . implode(', ', $kullanilan[$state['key']]) : ''))
                            ->collapsible()->reorderable()
                            ->deletable(self::yazabilir())->addable(self::yazabilir())
                            ->minItems(1)
                            ->columns(['default' => 1, 'md' => 2])
                            ->schema([
                                TextInput::make('label')->label('Görünen ad')->required()->maxLength(80)
                                    ->placeholder('Ör. Müşteri (yalnızca e-posta)'),
                                TextInput::make('key')->label('Kod')->required()->maxLength(40)
                                    ->regex('/^[a-z][a-z0-9_]{1,39}$/')
                                    ->helperText('Küçük harf, rakam ve alt çizgi. Ürünler türü bu kodla saklar.')
                                    ->distinct()
                                    ->disabled(fn ($state) => $state !== null && isset($kullanilan[$state]))
                                    ->dehydrated(),
                                Select::make('role')->label('Hesap rolü')->required()->native(false)
                                    ->options(['customer' => 'Müşteri', 'reseller' => 'Bayi (kendi müşterilerini açar)'])->default('customer'),
                                CheckboxList::make('services')->label('Kapsadığı hizmetler')->required()->minItems(1)
                                    ->options(['web' => 'Web barındırma (site, veritabanı)', 'mail' => 'E-posta'])->default(['web', 'mail'])->columns(2),
                            ]),
                    ]),
            ])->livewireSubmitHandler('kaydet')
                ->footer([
                    Actions::make([
                        Action::make('kaydet')->label('Kaydet')->submit('kaydet')->visible(self::yazabilir()),
                    ]),
                ]),
        ])->statePath('data');
    }

    public function kaydet(): void
    {
        abort_unless(self::yazabilir(), 403);
        $yeni = [];
        foreach ($this->form->getState()['turler'] ?? [] as $t) {
            $yeni[] = [
                'key' => (string) $t['key'],
                'label' => trim((string) $t['label']),
                'role' => $t['role'] === 'reseller' ? 'reseller' : 'customer',
                'services' => array_values(array_intersect(['web', 'mail'], (array) $t['services'])),
            ];
        }
        $anahtarlar = array_column($yeni, 'key');
        if (count($anahtarlar) !== count(array_unique($anahtarlar))) {
            Notification::make()->title('Aynı kod iki kez kullanılamaz')->danger()->send();

            return;
        }
        $eksik = array_diff_key(self::kullanilanlar(), array_flip($anahtarlar));
        if ($eksik) {
            $m = [];
            foreach ($eksik as $k => $urunler) {
                $m[] = "\"{$k}\" (" . implode(', ', $urunler) . ')';
            }
            Notification::make()->title('Kullanılan tür silinemez')
                ->body('Şu türler ürünlerde kullanılıyor: ' . implode('; ', $m) . '. Önce ürünlerin hesap türünü değiştirin.')
                ->danger()->persistent()->send();

            return;
        }
        Hostpanel::turleriKaydet($yeni);
        Notification::make()->title('Hesap türleri kaydedildi')->success()->send();
    }

    protected function getHeaderActions(): array
    {
        return [
            Action::make('gecisler')->label('Tüm paketler arasında geçişi aç')->icon('ri-arrow-up-down-line')
                ->visible(fn () => self::yazabilir() && (bool) Auth::user()?->hasPermission('admin.products.update'))
                ->requiresConfirmation()
                ->modalHeading('Paket geçişlerini aç')
                ->modalDescription('Hostpanel\'e bağlı her paket, aynı ödeme dönemine sahip diğer tüm Hostpanel paketlerine yükseltilebilir/düşürülebilir hale gelir. '
                    . 'Müşteri geçiş yaparken kullandığı kaynak yeni pakete sığmıyorsa geçiş engellenir ve ne kadar yer açması gerektiği gösterilir.')
                ->modalSubmitActionLabel('Geçişleri aç')
                ->action(function () {
                    $urunler = self::paketler();
                    DB::transaction(function () use ($urunler) {
                        foreach ($urunler as $u) {
                            $u->upgrades()->sync($urunler->where('id', '!=', $u->id)->pluck('id')->all());
                        }
                    });
                    Notification::make()->title($urunler->count() . ' paket arasında geçiş açıldı')->success()->send();
                }),
        ];
    }
}
