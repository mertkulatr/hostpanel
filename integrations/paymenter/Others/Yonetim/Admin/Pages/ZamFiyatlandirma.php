<?php

namespace Paymenter\Extensions\Others\Yonetim\Admin\Pages;

use App\Models\Category;
use App\Models\Currency;
use App\Models\Product;
use Filament\Actions\Action;
use Filament\Forms\Components\CheckboxList;
use Filament\Forms\Components\Radio;
use Filament\Forms\Components\Select;
use Filament\Forms\Components\TextInput;
use Filament\Forms\Components\Toggle;
use Filament\Forms\Concerns\InteractsWithForms;
use Filament\Forms\Contracts\HasForms;
use Filament\Notifications\Notification;
use Filament\Pages\Page;
use Filament\Schemas\Components\Actions;
use Filament\Schemas\Components\Form;
use Filament\Schemas\Components\Section;
use Filament\Schemas\Components\Utilities\Get;
use Filament\Schemas\Schema;
use Illuminate\Support\Facades\Auth;
use Paymenter\Extensions\Others\Yonetim\Kur;
use Paymenter\Extensions\Others\Yonetim\Zam;

/** Zam ve fiyatlandırma: mevcut hizmetlerin yenileme fiyatlarını topluca günceller (Zam.php). */
class ZamFiyatlandirma extends Page implements HasForms
{
    use InteractsWithForms;

    protected string $view = 'yonetim::zam-fiyatlandirma';

    protected static ?string $slug = 'zam-ve-fiyatlandirma';

    protected static ?string $title = 'Zam ve Fiyatlandırma';

    protected static ?string $navigationLabel = 'Zam ve Fiyatlandırma';

    protected static string|\BackedEnum|null $navigationIcon = 'ri-price-tag-3-line';

    protected static ?int $navigationSort = 2;

    public ?array $data = [];

    /** Önizlemesi yapılan seçim; Uygula yalnızca bunu uygular. */
    public ?array $secim = null;

    public ?array $sonuc = null;

    public static function canAccess(): bool
    {
        return (bool) Auth::user()?->hasPermission('admin.services.update');
    }

    private static function urunYetkisi(): bool
    {
        return (bool) Auth::user()?->hasPermission('admin.products.update');
    }

    public function mount(): void
    {
        $this->form->fill(['durumlar' => ['active'], 'yontem' => 'yuzde', 'faturalar' => true, 'urun_fiyati' => false]);
    }

    public function form(Schema $schema): Schema
    {
        $kurOto = Kur::durum()['aktif'];

        return $schema->components([
            Form::make([
                Section::make('1. Hangi hizmetler?')->description('Boş bırakılan alan "hepsi" demektir.')->columns(2)->schema([
                    Select::make('kategoriler')->label('Kategoriler')->multiple()->live()
                        ->options(fn () => Category::orderBy('name')->pluck('name', 'id')->all()),
                    Select::make('urunler')->label('Ürünler')->multiple()->searchable()->live()
                        ->options(fn (Get $get) => Product::when($get('kategoriler'), fn ($q, $k) => $q->whereIn('category_id', $k))
                            ->orderBy('category_id')->orderBy('sort')->orderBy('name')->pluck('name', 'id')->all()),
                    Select::make('donemler')->label('Fatura dönemi')->multiple()->options(fn () => Zam::donemler()),
                    Select::make('para')->label('Para birimi')->placeholder('Hepsi')->live()
                        ->options(fn () => Currency::pluck('code', 'code')->all()),
                    CheckboxList::make('durumlar')->label('Hizmet durumu')->options(Zam::DURUMLAR)->columns(3)->required(),
                ]),
                Section::make('2. Yeni fiyat nasıl belirlensin?')->columns(2)->schema([
                    Radio::make('yontem')->label('Yöntem')->live()->required()->columnSpanFull()->options([
                        'yuzde' => 'Yüzde zam (ör. %25)',
                        'tutar' => 'Sabit tutar ekle (ör. +20 ₺)',
                        'guncel' => 'Ürünün güncel fiyatına eşitle',
                    ])->descriptions([
                        'yuzde' => 'Her hizmetin şu anki fiyatı bu oranda artar. Eksi değer indirim yapar.',
                        'tutar' => 'Her hizmetin fiyatına bu tutar eklenir. Para birimi seçilmelidir.',
                        'guncel' => 'Önce Ürünler\'den plan fiyatlarını değiştirin; burada mevcut hizmetler o fiyata (seçenekler ve kupon dahil) çekilir.',
                    ]),
                    TextInput::make('deger')->label(fn (Get $get) => $get('yontem') === 'yuzde' ? 'Zam oranı' : 'Eklenecek tutar')
                        ->numeric()->minValue(fn (Get $get) => $get('yontem') === 'yuzde' ? -90 : -100000)->maxValue(100000)
                        ->prefix(fn (Get $get) => $get('yontem') === 'yuzde' ? '%' : ($get('para') ?: null))
                        ->required(fn (Get $get) => $get('yontem') !== 'guncel')
                        ->visible(fn (Get $get) => $get('yontem') !== 'guncel'),
                    Toggle::make('urun_fiyati')->label('Ürün fiyatlarını da aynı oranda artır (yeni satışlar)')->inline(false)
                        ->visible(fn (Get $get) => $get('yontem') === 'yuzde' && self::urunYetkisi())
                        ->helperText($kurOto ? 'TL fiyatlar artırılır; USD/EUR fiyatları döviz kurundan otomatik yeniden üretilir.'
                            : 'Seçilen ürünlerin plan fiyatları artırılır.'),
                    Toggle::make('faturalar')->label('Ödenmemiş yenileme faturalarını da güncelle')->inline(false)->columnSpanFull()
                        ->helperText('Açık: Kesilmiş ama henüz ödenmemiş (ve hiç ödeme alınmamış) yenileme faturasının tutarı da yeni fiyata çekilir. '
                            . 'Kapalı: O fatura eski fiyattan kalır, zam bir sonraki dönemde başlar.'),
                ]),
            ])->livewireSubmitHandler('onizle')
                ->footer([Actions::make([Action::make('onizle')->label('Önizle')->icon('ri-eye-line')->submit('onizle')])]),
        ])->statePath('data');
    }

    public function updatedData(): void
    {
        // seçim değişince eski önizleme geçersiz olur
        $this->secim = null;
        $this->sonuc = null;
    }

    public function onizle(): void
    {
        $d = $this->form->getState();
        if ($d['yontem'] === 'tutar' && empty($d['para'])) {
            Notification::make()->title('Sabit tutar için para birimi seçin')->warning()->send();

            return;
        }
        $d['urun_fiyati'] = !empty($d['urun_fiyati']) && self::urunYetkisi();
        $this->secim = $d;
        $this->sonuc = Zam::hesapla($d);
    }

    public function ozet(): string
    {
        $d = $this->secim ?? [];
        $y = match ($d['yontem'] ?? '') {
            'yuzde' => '%' . rtrim(rtrim(number_format((float) $d['deger'], 2, ',', ''), '0'), ',') . ' zam',
            'tutar' => ((float) $d['deger'] >= 0 ? '+' : '') . number_format((float) $d['deger'], 2, ',', '.') . ' ' . $d['para'],
            'guncel' => 'Güncel ürün fiyatına eşitleme',
            default => '',
        };
        $urun = !empty($d['urunler']) ? Product::whereIn('id', $d['urunler'])->pluck('name')->implode(', ')
            : (!empty($d['kategoriler']) ? Category::whereIn('id', $d['kategoriler'])->pluck('name')->implode(', ') : 'Tüm ürünler');

        return $y . ' — ' . $urun;
    }

    public function uygulaAction(): Action
    {
        return Action::make('uygula')->label('Zammı uygula')->icon('ri-check-line')->color('danger')
            ->requiresConfirmation()
            ->modalHeading('Fiyatlar güncellensin mi?')
            ->modalDescription(function () {
                $n = collect($this->sonuc['hizmetler'] ?? [])->where('degisir', true)->count();
                $f = count($this->sonuc['fiyatlar'] ?? []);

                return $n . ' hizmetin yenileme fiyatı' . ($f ? ' ve ' . $f . ' ürün plan fiyatı' : '') . ' değişecek. İşlem bu sayfadaki Geçmiş bölümünden geri alınabilir.';
            })
            ->modalSubmitActionLabel('Evet, uygula')
            ->visible(fn () => $this->secim !== null)
            ->action(function () {
                abort_unless(static::canAccess(), 403);
                $k = Zam::uygula($this->secim, $this->ozet());
                Notification::make()->title('Fiyatlar güncellendi')
                    ->body(count($k['hizmetler']) . ' hizmet, ' . count($k['fiyatlar']) . ' ürün fiyatı, ' . count($k['faturalar']) . ' fatura güncellendi.')
                    ->success()->send();
                $this->sonuc = Zam::hesapla($this->secim);
            });
    }

    public function geriAlAction(): Action
    {
        return Action::make('geriAl')->label('Geri al')->icon('ri-arrow-go-back-line')->color('gray')->size('sm')
            ->requiresConfirmation()
            ->modalHeading('Bu işlem geri alınsın mı?')
            ->modalDescription('İşlemden sonra elle değiştirilmemiş hizmet ve ürün fiyatları eski hâline döner; ödenmemiş faturalar da düzeltilir.')
            ->modalSubmitActionLabel('Geri al')
            ->action(function (array $arguments) {
                abort_unless(static::canAccess(), 403);
                $n = Zam::geriAl((string) ($arguments['dosya'] ?? ''));
                Notification::make()->title('İşlem geri alındı')
                    ->body($n['hizmet'] . ' hizmet, ' . $n['fiyat'] . ' ürün fiyatı, ' . $n['fatura'] . ' fatura eski hâline döndü.'
                        . ($n['atlanan'] ? ' ' . $n['atlanan'] . ' kayıt sonradan değiştirildiği için atlandı.' : ''))
                    ->success()->send();
                if ($this->secim) {
                    $this->sonuc = Zam::hesapla($this->secim);
                }
            });
    }
}
