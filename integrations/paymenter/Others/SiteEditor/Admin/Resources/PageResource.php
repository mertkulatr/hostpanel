<?php

namespace Paymenter\Extensions\Others\SiteEditor\Admin\Resources;

use App\Models\Category;
use App\Models\Product;
use Filament\Actions\Action;
use Filament\Actions\DeleteAction;
use Filament\Actions\EditAction;
use Filament\Actions\ReplicateAction;
use Filament\Forms\Components\Builder;
use Filament\Forms\Components\Builder\Block;
use Filament\Forms\Components\FileUpload;
use Filament\Forms\Components\Repeater;
use Filament\Forms\Components\RichEditor;
use Filament\Forms\Components\Select;
use Filament\Forms\Components\Textarea;
use Filament\Forms\Components\TextInput;
use Filament\Forms\Components\Toggle;
use Filament\Resources\Resource;
use Filament\Schemas\Components\Grid;
use Filament\Schemas\Components\Section;
use Filament\Schemas\Components\Utilities\Get;
use Filament\Schemas\Components\Utilities\Set;
use Filament\Schemas\Schema;
use Filament\Tables\Columns\IconColumn;
use Filament\Tables\Columns\TextColumn;
use Filament\Tables\Table;
use Illuminate\Database\Eloquent\Model;
use Illuminate\Support\Str;
use Paymenter\Extensions\Others\SiteEditor\Admin\Resources\PageResource\Pages;
use Paymenter\Extensions\Others\SiteEditor\Models\Page;

class PageResource extends Resource
{
    protected static ?string $model = Page::class;

    protected static ?string $slug = 'site-sayfalari';

    protected static ?string $modelLabel = 'sayfa';

    protected static ?string $pluralModelLabel = 'Sayfalar';

    protected static ?string $navigationLabel = 'Sayfalar ve bloklar';

    protected static string|\BackedEnum|null $navigationIcon = 'ri-layout-masonry-line';

    protected static string|\BackedEnum|null $activeNavigationIcon = 'ri-layout-masonry-fill';

    protected static string|\UnitEnum|null $navigationGroup = 'Site düzenleyici';

    protected static ?int $navigationSort = -10;

    public static function canViewAny(): bool
    {
        return (bool) auth()->user()?->hasPermission('admin.site_pages.view');
    }

    public static function canCreate(): bool
    {
        return (bool) auth()->user()?->hasPermission('admin.site_pages.update');
    }

    public static function canEdit(Model $record): bool
    {
        return self::canCreate();
    }

    public static function canDelete(Model $record): bool
    {
        return self::canCreate() && $record->kind === 'page';
    }

    public const ICONS = [
        'shield-check-line' => 'Kalkan / güvenlik', 'lock-line' => 'Kilit', 'mail-line' => 'E-posta', 'save-3-line' => 'Yedek',
        'dashboard-3-line' => 'Panel', 'flashlight-line' => 'Hız', 'rocket-2-line' => 'Roket', 'customer-service-2-line' => 'Destek',
        'server-line' => 'Sunucu', 'database-2-line' => 'Veritabanı', 'global-line' => 'Dünya / alan adı', 'cloud-line' => 'Bulut',
        'wordpress-line' => 'WordPress', 'code-s-slash-line' => 'Kod', 'hard-drive-3-line' => 'Disk', 'cpu-line' => 'İşlemci',
        'speed-up-line' => 'Performans', 'refresh-line' => 'Yenileme', 'time-line' => 'Saat', 'money-dollar-circle-line' => 'Para',
        'bank-card-line' => 'Kart', 'gift-line' => 'Hediye', 'star-line' => 'Yıldız', 'heart-line' => 'Kalp', 'check-double-line' => 'Onay',
        'shopping-bag-3-line' => 'Alışveriş', 'file-list-3-line' => 'Fatura / liste', 'user-line' => 'Kullanıcı', 'team-line' => 'Ekip',
        'settings-3-line' => 'Ayarlar', 'question-line' => 'Soru', 'information-line' => 'Bilgi', 'phone-line' => 'Telefon',
        'whatsapp-line' => 'WhatsApp', 'map-pin-line' => 'Konum', 'book-open-line' => 'Rehber', 'megaphone-line' => 'Duyuru',
    ];

    private static function icon(string $name = 'icon'): Select
    {
        return Select::make($name)->label('Simge')->options(self::ICONS)->searchable()->default('star-line');
    }

    private static function image(string $name = 'image'): FileUpload
    {
        return FileUpload::make($name)->label('Görsel')->image()->disk('public')->directory('site')->visibility('public')->maxSize(4096);
    }

    private static function blocks(): array
    {
        $title = fn ($label = 'Başlık') => TextInput::make('title')->label($label)->maxLength(200);

        return [
            Block::make('hero')->label('Kahraman alanı (büyük başlık)')->icon('ri-layout-top-2-line')->columns(2)->schema([
                TextInput::make('badge')->label('Küçük etiket')->maxLength(100)->placeholder('Yeni: ücretsiz SSL'),
                Select::make('style')->label('Görünüm')->options(['gradient' => 'Renkli geçiş', 'dark' => 'Koyu', 'plain' => 'Sade'])->default('gradient')->required(),
                TextInput::make('title')->label('Başlık')->required()->maxLength(200)->columnSpanFull(),
                Textarea::make('subtitle')->label('Alt metin')->rows(2)->maxLength(600)->columnSpanFull(),
                TextInput::make('primary_text')->label('Ana düğme yazısı')->maxLength(60),
                TextInput::make('primary_url')->label('Ana düğme bağlantısı')->maxLength(300)->placeholder('#paketler veya /sayfa/...'),
                TextInput::make('secondary_text')->label('İkinci düğme yazısı')->maxLength(60),
                TextInput::make('secondary_url')->label('İkinci düğme bağlantısı')->maxLength(300),
                self::image()->label('Sağdaki görsel (isteğe bağlı)')->columnSpanFull(),
            ]),
            Block::make('stats')->label('Rakamlar şeridi')->icon('ri-bar-chart-2-line')->schema([
                Repeater::make('items')->label('Rakamlar')->schema([
                    TextInput::make('value')->label('Değer')->required()->maxLength(30),
                    TextInput::make('label')->label('Açıklama')->required()->maxLength(60),
                ])->columns(2)->maxItems(6)->defaultItems(4)->reorderableWithButtons(),
            ]),
            Block::make('products')->label('Ürünler / fiyat kartları')->icon('ri-price-tag-3-line')->columns(2)->schema([
                $title()->default('Paketlerimiz'),
                TextInput::make('anchor')->label('Bağlantı adı (#)')->helperText('Düğmelerde #paketler gibi kullanmak için')->alphaDash()->maxLength(40),
                Textarea::make('subtitle')->label('Alt metin')->rows(2)->columnSpanFull(),
                Select::make('category_id')->label('Kategori')->placeholder('Tüm kategoriler')
                    ->options(fn () => Category::orderBy('sort')->pluck('name', 'id'))
                    ->helperText('Ürünler ve fiyatlar Mağaza > Ürünler bölümünden yönetilir ve buraya otomatik gelir. Ürün açıklamasındaki madde listesi kartta özellik olarak görünür.'),
                Select::make('highlight')->label('Öne çıkan ürün ("En popüler")')->placeholder('Yok')
                    ->options(fn () => Product::where('hidden', false)->orderBy('sort')->pluck('name', 'id')),
                TextInput::make('button')->label('Düğme yazısı')->default('Hemen al')->maxLength(40),
            ]),
            Block::make('features')->label('Özellik kutuları')->icon('ri-apps-2-line')->columns(2)->schema([
                $title(),
                Select::make('columns')->label('Sütun')->options(['2' => '2', '3' => '3', '4' => '4'])->default('3'),
                Textarea::make('subtitle')->label('Alt metin')->rows(2)->columnSpanFull(),
                Repeater::make('items')->label('Kutular')->schema([
                    self::icon(), TextInput::make('title')->label('Başlık')->required()->maxLength(80),
                    Textarea::make('text')->label('Metin')->rows(2)->maxLength(300)->columnSpanFull(),
                ])->columns(2)->columnSpanFull()->reorderableWithButtons()->collapsible()
                    ->itemLabel(fn (array $state) => $state['title'] ?? null),
            ]),
            Block::make('text')->label('Metin / içerik')->icon('ri-text')->schema([
                $title(), RichEditor::make('content')->label('İçerik')->required(),
            ]),
            Block::make('image_text')->label('Görsel + metin')->icon('ri-image-line')->columns(2)->schema([
                $title()->columnSpanFull(),
                RichEditor::make('content')->label('Metin')->columnSpanFull(),
                self::image()->required(),
                Select::make('side')->label('Görsel tarafı')->options(['right' => 'Sağda', 'left' => 'Solda'])->default('right'),
                TextInput::make('button_text')->label('Düğme yazısı')->maxLength(60),
                TextInput::make('button_url')->label('Düğme bağlantısı')->maxLength(300),
            ]),
            Block::make('faq')->label('Sık sorulan sorular')->icon('ri-question-answer-line')->schema([
                $title()->default('Sık sorulan sorular'),
                Repeater::make('items')->label('Sorular')->schema([
                    TextInput::make('q')->label('Soru')->required()->maxLength(200),
                    Textarea::make('a')->label('Cevap')->required()->rows(3)->maxLength(2000),
                ])->reorderableWithButtons()->collapsible()->itemLabel(fn (array $state) => $state['q'] ?? null),
            ]),
            Block::make('cta')->label('Çağrı kutusu')->icon('ri-cursor-line')->columns(2)->schema([
                $title()->required()->columnSpanFull(),
                Textarea::make('text')->label('Metin')->rows(2)->columnSpanFull(),
                TextInput::make('button_text')->label('Düğme yazısı')->maxLength(60),
                TextInput::make('button_url')->label('Düğme bağlantısı')->maxLength(300),
            ]),
            Block::make('notice')->label('Duyuru / uyarı kutusu')->icon('ri-megaphone-line')->columns(2)->schema([
                Select::make('style')->label('Renk')->options(['info' => 'Mavi (bilgi)', 'success' => 'Yeşil', 'warning' => 'Turuncu (uyarı)', 'danger' => 'Kırmızı'])->default('info')->required(),
                TextInput::make('link_text')->label('Bağlantı yazısı')->maxLength(60),
                Textarea::make('text')->label('Metin')->required()->rows(2)->maxLength(600)->columnSpanFull(),
                TextInput::make('link_url')->label('Bağlantı')->maxLength(300)->columnSpanFull(),
            ]),
            Block::make('links')->label('Hızlı bağlantı kartları')->icon('ri-links-line')->schema([
                $title(),
                Repeater::make('items')->label('Kartlar')->schema([
                    self::icon(), TextInput::make('title')->label('Başlık')->required()->maxLength(60),
                    TextInput::make('text')->label('Açıklama')->maxLength(120), TextInput::make('url')->label('Bağlantı')->required()->maxLength(300),
                ])->columns(2)->reorderableWithButtons()->collapsible()->itemLabel(fn (array $state) => $state['title'] ?? null),
            ]),
            Block::make('html')->label('Özel HTML')->icon('ri-code-s-slash-line')->schema([
                Textarea::make('html')->label('HTML kodu')->rows(8)->helperText('Harita, video, canlı destek kodu gibi yerleştirmeler için. Yalnızca güvendiğiniz kodu ekleyin.'),
            ]),
        ];
    }

    public static function form(Schema $schema): Schema
    {
        return $schema->components([
            Section::make('Sayfa')->columns(3)->columnSpanFull()->schema([
                TextInput::make('title')->label('Başlık')->required()->maxLength(200)->live(onBlur: true)
                    ->afterStateUpdated(function (Get $get, Set $set, ?string $old, ?string $state) {
                        if (($get('slug') ?? '') === Str::slug((string) $old)) {
                            $set('slug', Str::slug((string) $state));
                        }
                    }),
                TextInput::make('slug')->label('Adres')->prefix('/sayfa/')->required()->alphaDash()->maxLength(120)->unique(ignoreRecord: true),
                Select::make('kind')->label('Sayfa türü')->options(Page::KINDS)->default('page')->required()->live()
                    ->rules([fn (?Model $record) => function (string $attribute, $value, \Closure $fail) use ($record) {
                        if ($value !== 'page' && Page::where('kind', $value)->when($record, fn ($q) => $q->whereKeyNot($record->getKey()))->exists()) {
                            $fail('Bu türde yalnızca bir sayfa olabilir; mevcut olanı düzenleyin.');
                        }
                    }]),
                Toggle::make('is_published')->label('Yayında')->default(true),
                Toggle::make('show_in_nav')->label('Üst menüde göster')->visible(fn (Get $get) => $get('kind') === 'page'),
                Toggle::make('show_in_footer')->label('Alt bilgide göster')->visible(fn (Get $get) => $get('kind') === 'page'),
                TextInput::make('sort')->label('Sıra')->numeric()->default(0),
                TextInput::make('meta_description')->label('Arama motoru açıklaması')->maxLength(300)->columnSpan(2),
            ]),
            Builder::make('blocks')->label('Bloklar')->blocks(self::blocks())->columnSpanFull()
                ->addActionLabel('Blok ekle')->reorderableWithButtons()->cloneable()->collapsible()->collapsed()->blockNumbers(false)
                ->helperText('Blokları ekleyin, sürükleyerek veya oklarla sıralayın, kopyalayın. Kaydettiğiniz anda sitede görünür.'),
        ]);
    }

    public static function table(Table $table): Table
    {
        return $table
            ->defaultSort('sort')
            ->columns([
                TextColumn::make('title')->label('Başlık')->searchable()->sortable()
                    ->description(fn (Page $r) => $r->kind === 'page' ? '/sayfa/' . $r->slug : Page::KINDS[$r->kind]),
                TextColumn::make('blocks')->label('Blok')->state(fn (Page $r) => count($r->blocks ?? [])),
                IconColumn::make('is_published')->label('Yayında')->boolean(),
                IconColumn::make('show_in_nav')->label('Menü')->boolean(),
                IconColumn::make('show_in_footer')->label('Alt bilgi')->boolean(),
                TextColumn::make('updated_at')->label('Güncellendi')->since()->sortable(),
            ])
            ->recordActions([
                Action::make('view')->label('Görüntüle')->icon('ri-external-link-line')->url(fn (Page $r) => $r->url(), true),
                EditAction::make(),
                ReplicateAction::make()->label('Kopyala')->excludeAttributes(['kind'])
                    ->mutateRecordDataUsing(fn (array $data) => ['title' => $data['title'] . ' (kopya)', 'slug' => $data['slug'] . '-kopya-' . Str::lower(Str::random(4)), 'kind' => 'page', 'is_published' => false] + $data)
                    ->visible(fn () => self::canCreate()),
                DeleteAction::make(),
            ]);
    }

    public static function getPages(): array
    {
        return [
            'index' => Pages\ListPages::route('/'),
            'create' => Pages\CreatePage::route('/create'),
            'edit' => Pages\EditPage::route('/{record}/edit'),
        ];
    }
}
