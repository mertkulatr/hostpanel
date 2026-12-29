<?php

namespace Paymenter\Extensions\Others\Yasal\Admin\Resources;

use Filament\Actions\Action;
use Filament\Actions\DeleteAction;
use Filament\Actions\EditAction;
use Filament\Forms\Components\RichEditor;
use Filament\Forms\Components\Textarea;
use Filament\Forms\Components\TextInput;
use Filament\Forms\Components\Toggle;
use Filament\Infolists\Components\TextEntry;
use Filament\Resources\Resource;
use Filament\Schemas\Components\Section;
use Filament\Schemas\Components\Utilities\Get;
use Filament\Schemas\Components\Utilities\Set;
use Filament\Schemas\Schema;
use Filament\Tables\Columns\IconColumn;
use Filament\Tables\Columns\TextColumn;
use Filament\Tables\Table;
use Illuminate\Database\Eloquent\Model;
use Illuminate\Support\HtmlString;
use Illuminate\Support\Str;
use Paymenter\Extensions\Others\Yasal\Admin\Resources\MetinResource\Pages;
use Paymenter\Extensions\Others\Yasal\Models\Metin;
use Paymenter\Extensions\Others\Yasal\Yasal;

class MetinResource extends Resource
{
    protected static ?string $model = Metin::class;

    protected static ?string $slug = 'yasal-metinler';

    protected static ?string $modelLabel = 'yasal metin';

    protected static ?string $pluralModelLabel = 'Yasal metinler';

    protected static ?string $navigationLabel = 'Metinler';

    protected static string|\BackedEnum|null $navigationIcon = 'ri-scales-3-line';

    protected static string|\BackedEnum|null $activeNavigationIcon = 'ri-scales-3-fill';

    protected static string|\UnitEnum|null $navigationGroup = 'Yasal metinler';

    protected static ?int $navigationSort = 1;

    public static function canViewAny(): bool
    {
        return (bool) auth()->user()?->hasPermission('admin.yasal.view');
    }

    public static function canCreate(): bool
    {
        return (bool) auth()->user()?->hasPermission('admin.yasal.update');
    }

    public static function canEdit(Model $record): bool
    {
        return self::canCreate();
    }

    public static function canDelete(Model $record): bool
    {
        // onaylanmış metin silinmez (kayıtlar ona bağlı); yayından kaldırılabilir
        return self::canCreate() && !$record->onaylar()->exists();
    }

    public static function degiskenYardimi(): HtmlString
    {
        $l = collect(Yasal::degiskenler())->map(fn ($a, $k) => '<code>{' . $k . '}</code> ' . e($a))->implode(' · ');

        return new HtmlString('Metinde süslü parantezli yer tutucular kullanılabilir; sayfada firma bilgileriyle değiştirilir '
            . '(firma bilgileri: Metinler listesinde "Firma bilgileri" düğmesi). ' . $l
            . '<br>İçerik her kaydedildiğinde sürüm numarası artar; eski sürümler saklanır ve müşterinin onayladığı sürüm her zaman görüntülenebilir.');
    }

    public static function form(Schema $schema): Schema
    {
        return $schema->components([
            Section::make('Metin')->columns(3)->columnSpanFull()->schema([
                TextInput::make('baslik')->label('Başlık')->required()->maxLength(200)->live(onBlur: true)
                    ->afterStateUpdated(function (Get $get, Set $set, ?string $old, ?string $state) {
                        if (($get('slug') ?? '') === Str::slug((string) $old)) {
                            $set('slug', Str::slug((string) $state));
                        }
                    })->columnSpan(2),
                TextInput::make('slug')->label('Adres')->prefix('/yasal/')->required()->alphaDash()->maxLength(120)->unique(ignoreRecord: true),
                Textarea::make('ozet')->label('Kısa açıklama')->rows(2)->maxLength(500)->columnSpanFull()
                    ->helperText('Yasal bilgiler listesinde ve arama motorlarında görünür.'),
                Toggle::make('yayinda')->label('Yayında')->default(true),
                Toggle::make('siparis_onay')->label('Siparişte okutup onaylat')->default(false)
                    ->helperText('Açıksa müşteri sepette bu metni kabul etmeden sipariş veremez; onay kaydı tutulur.'),
                Toggle::make('siparis_bilgi')->label('Siparişte bilgilendirme olarak göster')->default(false)
                    ->helperText('Metin sepette bağlantı olarak görünür, kabul istenmez. KVKK aydınlatma metni için bunu kullanın: aydınlatma, sözleşme onayı veya açık rıza ile birleştirilmez.'),
                Toggle::make('altbilgi')->label('Alt bilgide bağlantı göster')->default(true),
                TextInput::make('sira')->label('Sıra')->numeric()->default(0),
                TextEntry::make('surum')->label('Sürüm')->state(fn (?Metin $record) => $record ? $record->surum . ' (son değişiklik ' . $record->updated_at->translatedFormat('d M Y H:i') . ')' : 'Yeni')
                    ->visibleOn('edit'),
            ]),
            Section::make('İçerik')->columnSpanFull()->description(self::degiskenYardimi())->schema([
                RichEditor::make('icerik')->hiddenLabel()->required()->extraInputAttributes(['style' => 'min-height: 32rem']),
            ]),
        ]);
    }

    public static function table(Table $table): Table
    {
        return $table
            ->defaultSort('sira')
            ->columns([
                TextColumn::make('baslik')->label('Başlık')->searchable()->sortable()->description(fn (Metin $r) => '/yasal/' . $r->slug),
                TextColumn::make('surum')->label('Sürüm')->sortable(),
                IconColumn::make('yayinda')->label('Yayında')->boolean(),
                IconColumn::make('siparis_onay')->label('Siparişte onay')->boolean(),
                IconColumn::make('altbilgi')->label('Alt bilgi')->boolean(),
                TextColumn::make('onaylar_count')->label('Onay')->counts('onaylar')->sortable(),
                TextColumn::make('updated_at')->label('Güncellendi')->since()->sortable(),
            ])
            ->recordActions([
                Action::make('view')->label('Görüntüle')->icon('ri-external-link-line')->url(fn (Metin $r) => $r->url(), true),
                EditAction::make(),
                DeleteAction::make(),
            ]);
    }

    public static function getPages(): array
    {
        return [
            'index' => Pages\ListMetinler::route('/'),
            'create' => Pages\CreateMetin::route('/create'),
            'edit' => Pages\EditMetin::route('/{record}/edit'),
        ];
    }
}
