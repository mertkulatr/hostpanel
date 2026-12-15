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
            Action::make('kaynaklar')->label('Özellik seçeneklerini oluştur')->icon('ri-equalizer-line')
                ->visible(fn () => self::yazabilir() && (bool) Auth::user()?->hasPermission('admin.config_options.create'))
                ->requiresConfirmation()
                ->modalHeading('Değiştirilebilir paket özellikleri')
                ->modalDescription('Müşterinin "Mevcut paketin özelliklerini değiştir" ekranı için Web disk alanı, E-posta disk alanı ve Posta kutusu sayısı '
                    . 'seçenekleri oluşturulur ve Hostpanel paketlerine bağlanır (web özelliği yalnızca web içeren, e-posta özellikleri yalnızca e-posta içeren paketlere). '
                    . 'Seçenekler GİZLİ oluşturulur: Yapılandırma > Yapılandırma seçenekleri sayfasında kademelerin fiyatlarını girip "Gizli" işaretini kaldırınca müşteriye görünür. '
                    . 'Var olan seçenekler yeniden oluşturulmaz, yalnızca yeni paketlere bağlanır.')
                ->modalSubmitActionLabel('Oluştur')
                ->action(function () {
                    $n = self::ozellikSecenekleri();
                    Notification::make()->title($n['yeni'] . ' seçenek oluşturuldu, ' . $n['bag'] . ' paket bağlandı')
                        ->body('Fiyatları girip "Gizli" işaretini kaldırın: Yapılandırma > Yapılandırma seçenekleri.')->success()->send();
                }),
        ];
    }

    /** Paket özellik seçenekleri: [anahtar, ad, kapsam, kademeler (değer => etiket)] */
    public const OZELLIKLER = [
        ['disk_mb', 'Web disk alanı', 'web', [5120 => '5 GB', 10240 => '10 GB', 20480 => '20 GB', 51200 => '50 GB']],
        ['mail_disk_mb', 'E-posta disk alanı', 'mail', [1024 => '1 GB', 5120 => '5 GB', 10240 => '10 GB', 25600 => '25 GB']],
        ['max_mailboxes', 'Posta kutusu sayısı', 'mail', [5 => '5 posta kutusu', 10 => '10 posta kutusu', 25 => '25 posta kutusu', 50 => '50 posta kutusu', 100 => '100 posta kutusu']],
    ];

    public static function ozellikSecenekleri(): array
    {
        $urunler = self::paketler();
        $donemler = $urunler->flatMap(fn ($u) => $u->plans->where('type', 'recurring')->map(fn ($p) => $p->billing_period . '|' . $p->billing_unit))->unique()->values();
        $para = config('settings.default_currency', 'TRY');
        $out = ['yeni' => 0, 'bag' => 0];
        DB::transaction(function () use ($urunler, $donemler, $para, &$out) {
            foreach (self::OZELLIKLER as $sira => [$env, $ad, $kapsam, $kademeler]) {
                $o = \App\Models\ConfigOption::whereNull('parent_id')->where('env_variable', $env)->first();
                if (!$o) {
                    $o = \App\Models\ConfigOption::create(['name' => $ad, 'env_variable' => $env, 'type' => 'select', 'sort' => 100 + $sira,
                        'hidden' => true, 'upgradable' => true,
                        'description' => 'Paketle gelen miktar yerine farklı bir miktar seçebilirsiniz. Ücret farkı faturanıza eklenir.']);
                    $cocuklar = ['' => 'Paketle gelen'] + $kademeler;
                    $i = 0;
                    foreach ($cocuklar as $deger => $etiket) {
                        $c = \App\Models\ConfigOption::create(['name' => $etiket, 'env_variable' => (string) $deger, 'type' => 'select',
                            'parent_id' => $o->id, 'sort' => $i++, 'hidden' => false, 'upgradable' => true]);
                        if ($deger === '') {
                            $c->plans()->create(['name' => 'Ücretsiz', 'type' => 'free', 'billing_period' => 0, 'billing_unit' => 'month']);
                            continue;
                        }
                        foreach ($donemler as $j => $d) {
                            [$per, $unit] = explode('|', $d);
                            $plan = $c->plans()->create(['name' => $per . ' ' . $unit, 'type' => 'recurring', 'billing_period' => (int) $per, 'billing_unit' => $unit, 'sort' => $j]);
                            $plan->prices()->create(['currency_code' => $para, 'price' => 0, 'setup_fee' => 0]);
                        }
                    }
                    $out['yeni']++;
                }
                $hedef = $urunler->filter(function ($u) use ($kapsam, $env) {
                    $a = \App\Helpers\ExtensionHelper::settingsToArray($u->settings);
                    // kutu başı kotalı pakette e-posta alanı kotadan hesaplanır: "E-posta disk alanı" bağlanmaz
                    if ($env === 'mail_disk_mb' && (int) ($a['mailbox_mb'] ?? 0) > 0) {
                        return false;
                    }

                    return in_array($kapsam, Hostpanel::tur($a['role'] ?? 'customer')['services'], true);
                })->pluck('id');
                $once = $o->products()->pluck('products.id');
                $o->products()->syncWithoutDetaching($hedef->all());
                $out['bag'] += $hedef->diff($once)->count();
            }
        });

        return $out;
    }
}
